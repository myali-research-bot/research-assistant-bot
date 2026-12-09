# -*- coding: utf-8 -*-
"""معرّف صاحب البوت بييجي من البيئة/السيكرت بس — مفيش رقم مدفون في الكود.

What this suite protects:
  • The repo is public and bot.py carried `int(os.environ.get("OWNER_ID", "<real id>"))`: anyone reading the file got the
    owner's Telegram id, and a run that forgot OWNER_ID silently fell back to that id. The default is gone; with no
    OWNER_ID the owner is 0 (no owner) and the workflow warns instead of pretending everything is fine.
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

n = 0


def chk(name, cond, info=""):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else str(info)[:400])
    if not cond:
        sys.exit(1)


src = open(os.path.join(HERE, "bot.py"), encoding="utf-8").read()
chk("مفيش رقم مالك مدفون كـdefault في bot.py",
    not re.search(r'os\.environ\.get\("OWNER_ID"\s*,\s*"\d+"', src),
    re.search(r'.{0,40}OWNER_ID.{0,60}', src).group(0) if re.search(r'OWNER_ID', src) else "")
chk("ومفيش رقم مالك مكتوب صريح في الكود",
    not re.search(r'\b\d{9,}\b', src.split("OWNER")[0] + src.split("OWNER", 1)[1][:200]),
    "رقم طويل قريب من OWNER")

env = dict(os.environ, TELEGRAM_TOKEN="123:abc")
env.pop("OWNER_ID", None)
out = subprocess.run([sys.executable, "-c", "import bot; print('OWNER=%d' % bot.OWNER)"],
                     cwd=HERE, env=env, capture_output=True, text=True, timeout=60)
chk("من غير OWNER_ID: البوت بيشتغل والمالك = 0 (مش رقم قديم)",
    "OWNER=0" in out.stdout, (out.stdout[-300:], out.stderr[-300:]))

env2 = dict(env, OWNER_ID="100000001")
out2 = subprocess.run([sys.executable, "-c", "import bot; print('OWNER=%d' % bot.OWNER)"],
                      cwd=HERE, env=env2, capture_output=True, text=True, timeout=60)
chk("ومع OWNER_ID في البيئة: بياخده زي ما هو", "OWNER=100000001" in out2.stdout,
    (out2.stdout[-300:], out2.stderr[-300:]))

# الوركفلوح لازم يمرّره من السيكرت، وميكونش مكتوب حرفيًا في أي وركفلو.
import glob  # noqa: E402

bad = []
for path in glob.glob(os.path.join(HERE, ".github", "workflows", "*.yml")):
    text = open(path, encoding="utf-8").read()
    for line in text.splitlines():
        if "OWNER_ID" in line and re.search(r"\d{9,}", line):
            bad.append((os.path.basename(path), line.strip()))
chk("مفيش وركفلو فيه رقم مالك حرفي", not bad, bad)
chk("والوركفلوح بتمرّر OWNER_ID من السيكرت",
    all("secrets.OWNER_ID" in open(p, encoding="utf-8").read()
        for p in (os.path.join(HERE, ".github", "workflows", n2) for n2 in ("bot.yml", "video-bot.yml"))),
    "سيكرت ناقص")

# ---------------------------------------- مفيش متغير عام اسمه token بيتستخدم في أكتر من غرض
import re as _re  # noqa: E402

_bad = []
for _path in ("bot.py", os.path.join("video_bot", "record_start.py"),
              os.path.join("video_bot", "users_store.py"),
              os.path.join("video_bot", "record_delivery.py")):
    _src = open(os.path.join(HERE, _path), encoding="utf-8").read()
    for _i, _line in enumerate(_src.splitlines(), 1):
        if _re.match(r"\s+(self\.)?token\s*=", _line):
            _bad.append((_path, _i, _line.strip()[:60]))
chk("مفيش متغير اسمه token في مسار الكتابة على الستور (أسماء صريحة: store_token/bot_token)",
    not _bad, _bad)

print()
print("checks: %d, failed: 0" % n)
sys.stdout.flush()
os._exit(0)
