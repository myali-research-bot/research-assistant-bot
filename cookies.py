# -*- coding: utf-8 -*-
"""كوكيز التحميل: صاحب الحساب بيرفع ملف cookies.txt مرة واحدة، والبوت يحفظه مشفّر ويستخدمه لوحده.

قواعد ثابتة:
  • محتوى الملف مايتطبعش في أي لوج ومايرجعش في أي رسالة: الرسائل بتقول عدد السطور والمواقع بس.
  • الملف بيتحفظ مشفّر (نفس تشفير النسخ الاحتياطي) في الستور الخاص، مش في الريبو العام.
  • النسخة المؤقتة على القرص بتتمسح بعد الحفظ، ونسخة الاستخدام بتتمسح بعد كل تنزيل.
"""
from __future__ import annotations

import base64
import os
import stat
import tempfile
import time

import backup
import store

PATH = "download/cookies.enc"
MAX_BYTES = 2 * 1024 * 1024
# المواقع اللي البوت بيحاول ينزّل منها؛ ملف مفيهوش ولا واحد منهم مش ملف مفيد
HINTS = ("facebook", "fbcdn", "instagram", "youtube", "googlevideo", "tiktok", "twitter", "x.com",
         "reddit", "threads", "snapchat", "pinterest")


def parse_netscape(raw):
    """(ok, why, lines, domains): بيرفض أي ملف مش Netscape حقيقي، وبيقول السبب بالعربي."""
    if not raw:
        return False, "الملف فاضي.", 0, []
    if len(raw) > MAX_BYTES:
        return False, "الملف أكبر من ٢ ميجا — ده مش ملف كوكيز عادي.", 0, []
    try:
        text = raw.decode("utf-8")
    except Exception:
        try:
            text = raw.decode("latin-1")
        except Exception:
            return False, "مقدرتش أقرا الملف كنص.", 0, []
    if text.lstrip()[:1] in ("{", "["):
        return False, "ده مش ملف Netscape — ده تصدير JSON. صدّر الكوكيز من إضافة بتطلع cookies.txt.", 0, []
    lines, domains = 0, []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 7:
            continue
        dom = parts[0].strip().lstrip(".").lower()
        if not dom:
            continue
        lines += 1
        if dom not in domains:
            domains.append(dom)
    if not lines:
        return False, "مفيش أي سطر كوكي صالح في الملف (كل سطر لازم ٧ حقول مفصولة بـTab).", 0, []
    if not any(any(h in d for h in HINTS) for d in domains):
        return False, "الملف فيه كوكيز لمواقع مش من اللي البوت بيدعمها (%s)." % "، ".join(domains[:4]), 0, []
    return True, "", lines, domains[:8]


def save(raw):
    """(ok, message). بيتحقق الأول، وبعدين يحفظ مشفّر. رسالة الفشل بتقول السبب ومفيش محتوى ملف فيها."""
    ok, why, lines, domains = parse_netscape(raw)
    if not ok:
        return False, why
    try:
        secret, _source = backup._keymaterial(require_env=True)   # a key stored next to the file protects nothing
    except RuntimeError:
        return False, "مش هينفع أحفظ الكوكيز دلوقتي: مفتاح التشفير مش متظبط على السيرفر. كلّم الإدارة، ومفيش حاجة اتسجلت."
    blob = backup.seal(raw, secret)
    record = {"v": 1, "ts": time.time(), "lines": lines, "domains": domains,
              "blob": base64.b64encode(blob).decode("ascii")}
    if not store.put(PATH, record):
        return False, "مقدرتش أحفظ الملف في الستور دلوقتي. جرّب تاني بعد شوية."
    return True, ("✅ اتسجّل %s سطر كوكي لـ%s.\nبيتحفظ مشفّر، ومش بيتبعت ولا بيظهر في أي رسالة — بيتستخدم في التنزيل بس."
                  % (lines, "، ".join(domains)))


def _record():
    rec = store.get(PATH, None)
    return rec if isinstance(rec, dict) and rec.get("blob") else None


def status():
    """اللي محفوظ، من غير ما نفك التشفير: عدد السطور والمواقع وتاريخ الحفظ."""
    rec = _record()
    if not rec:
        return None
    return {"ts": rec.get("ts"), "lines": rec.get("lines") or 0, "domains": rec.get("domains") or []}


def load_raw():
    """نص ملف الكوكيز، أو None لو مفيش أو المفتاح غلط أو الملف اتكسر."""
    rec = _record()
    if not rec:
        return None
    try:
        blob = base64.b64decode(rec["blob"])
    except Exception:
        return None
    keys = []
    try:
        keys.append(backup._keymaterial()[0])
    except Exception:
        pass
    try:
        keys.extend(backup._all_keys())
    except Exception:
        pass
    for secret in keys:
        try:
            plain = backup.unseal(blob, secret)
        except Exception:
            plain = None
        if plain:
            return plain
    return None


def materialize():
    """نسخة مؤقتة (0600) للاستخدام في التنزيل، أو None. المستدعي بيمسحها بـdrop()."""
    raw = load_raw()
    if not raw:
        return None
    d = tempfile.mkdtemp(prefix="ck")
    try:
        os.chmod(d, stat.S_IRWXU)
    except Exception:
        pass
    path = os.path.join(d, "cookies.txt")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(raw)
    return path


def drop(path):
    """بيمسح نسخة الاستخدام وخلاص."""
    if not path:
        return
    try:
        os.unlink(path)
    except Exception:
        pass
    try:
        os.rmdir(os.path.dirname(path))
    except Exception:
        pass


def clear():
    """True لو مفيش كوكيز محفوظة بعد المسح."""
    store.delete(PATH)
    return _record() is None
