# -*- coding: utf-8 -*-
"""السقف الكلي لازم يوقف الطلب ويقول للمستخدم، حتى لما الحجم مش معروف قبل التنزيل.

What this suite protects:
  • A page with a bare <video src> (generic extractor) gives no filesize, so every candidate's est is None and every
    entry "fits" on paper. The request budget is only enforced by yt-dlp's max_filesize, and yt-dlp skips an oversize
    file silently: no exception, no requested_downloads, no file. _download_entry then burned six attempts and raised
    MediaError(no_file), download() caught it as "continue", and `stopped` never became True — so a 10x40MB page under
    a 196MB cap returned 4 files with an EMPTY note: the customer never learned that 6 files were dropped.
  • The fix must stop at the first silent skip (not six attempts) and turn it into a budget stop with the note
    «وقفت عند 4 من 10 ملف».
"""
import os
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "video_bot"))
os.environ.setdefault("NO_SELF_UPDATE", "1")

import media, platforms, settings as vs  # noqa: E402

MB = 1048576
WORK = Path(tempfile.mkdtemp())
BASE = replace(vs.load_settings(require_token=False), work_dir=WORK,
               max_bytes=2000 * MB, max_items=12, keep_files=True, cookies_file=None)
PLAT = platforms.detect("https://example.com/watch")

FILES = 10
SIZE = 40 * MB

n = 0


def chk(name, cond, info=""):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else str(info)[:400])
    if not cond:
        sys.exit(1)


def page():
    """صفحة فيها <video src> من غير filesize: المستخرِج العام بيرجع نسخة واحدة بحجم مجهول."""
    return {"id": "album", "title": "صفحة", "entries": [
        {"id": "e%d" % i, "title": "ملف %d" % i, "ext": "mp4",
         "formats": [{"format_id": "f%d" % i, "url": "https://cdn.example.com/e%d.mp4" % i}]}
        for i in range(FILES)]}


ATTEMPTS = []


def fake_run(entry, cand, settings, budget=None):
    """نفس سلوك yt-dlp مع max_filesize: الحجم معروف للسيرفر، فالملف الأكبر من الباقي بيتخطى في صمت."""
    ATTEMPTS.append(entry["id"])
    left = budget.left() if budget is not None else None
    if left is not None and SIZE > left:
        return None
    path = settings.work_dir / ("%s-%d.mp4" % (entry["id"], len(ATTEMPTS)))
    path.write_bytes(b"x" * SIZE)
    return path


def run_with(cap_mb):
    ATTEMPTS.clear()
    for old in WORK.glob("*.mp4"):
        old.unlink()
    # التست ده عن السقف مش عن حاجز اللينكات: الحاجز بيعمل DNS فمش محتاجينه هنا.
    media.check_url = lambda url: url
    media._extract = lambda url, settings: page()
    media._candidates = lambda entry, audio_only: [
        media.Candidate(entry["formats"][0]["format_id"], 720, "mp4", None, 0, "mp4")]
    media._run_download = fake_run
    return media.download("https://example.com/watch", replace(BASE, max_total_bytes=cap_mb * MB), "auto")


# --------------------------------------------------------------- ١) سقف ١٩٦: ٤ من ١٠ + ملاحظة
items = run_with(196)
note = getattr(items[0], "note", "") or ""
chk("سقف ١٩٦: نزّل ٤ ملفات (١٦٠ ميجا)", len(items) == 4 and sum(i.size for i in items) == 4 * SIZE,
    (len(items), [i.size for i in items]))
chk("والمستخدم أخد ملاحظة صريحة، مش سكوت", note != "", note)
chk("الملاحظة بتقول وقفت عند 4 من 10", "4 من 10" in note, note)
chk("ومفيش ملف واحد اتخانق عليه ٦ محاولات", ATTEMPTS.count("e4") <= 1, ATTEMPTS)
chk("الذروة على القرص في حدود السقف",
    sum(p.stat().st_size for p in WORK.glob("*.mp4")) <= 196 * MB,
    sum(p.stat().st_size for p in WORK.glob("*.mp4")))

# --------------------------------------------------------------- ٢) سقف ٥٠: ١ من ١٠
items = run_with(50)
note = getattr(items[0], "note", "") or ""
chk("سقف ٥٠: نزّل ملف واحد", len(items) == 1 and items[0].size == SIZE, (len(items),))
chk("وقّف عند 1 من 10 وقال السبب", "1 من 10" in note and "50" in note, note)

# --------------------------------------------------------------- ٣) سقف ٢٠٠: ٥ من ١٠ (كانت شغالة)
items = run_with(200)
note = getattr(items[0], "note", "") or ""
chk("سقف ٢٠٠: ٥ ملفات", len(items) == 5, len(items))
chk("ووقّف عند 5 من 10", "5 من 10" in note, note)

# --------------------------------------------------------------- ٤) سقف واسع: مفيش قطع ولا ملاحظة
items = run_with(2000)
chk("سقف واسع: نزّل العشرة كلهم", len(items) == FILES, len(items))
chk("ومن غير أي ملاحظة قطع", not getattr(items[0], "note", ""), getattr(items[0], "note", ""))

# --------------------------------------------------------------- ٥) ملف واحد أكبر من السقف كله
ATTEMPTS.clear()
media.check_url = lambda url: url
for old in WORK.glob("*.mp4"):
    old.unlink()
media._extract = lambda url, settings: {"id": "one", "title": "ملف", "ext": "mp4",
                                        "formats": [{"format_id": "f", "url": "https://cdn.example.com/one.mp4"}]}
media._candidates = lambda entry, audio_only: [media.Candidate("f", 720, "mp4", None, 0, "mp4")]
media._run_download = fake_run
try:
    media.download("https://example.com/watch", replace(BASE, max_total_bytes=30 * MB), "auto")
    chk("ملف واحد أكبر من السقف: لازم يترفض", False, "عدّى من غير رفض")
except media.TooLarge as error:
    msg = str(error)
    chk("ملف واحد أكبر من السقف: رفض بيقول السبب (سقف الطلب) مش «مفيش ملف»",
        "سقف الطلب" in msg and "30.0" in msg, msg)
    chk("ومن غير رقم حجم مفبرك (مفيش «الملف حجمه 30.0 ميجا»)",
        "الملف حجمه" not in msg and "حجمه 30.0" not in msg, msg)
except media.MediaError as error:
    chk("ملف واحد أكبر من السقف: رفض برسالة حجم، مش «مفيش ملف»", False, str(error))
chk("ومحاولش الملف ده ٦ مرات", ATTEMPTS.count("f") <= 1, ATTEMPTS)

print()
print("checks: %d, failed: 0" % n)
sys.stdout.flush()
os._exit(0)
