# -*- coding: utf-8 -*-
"""بوت التنزيل المستقل بيرد على /start فعلاً — لوب كامل على API مزيّف، من غير توكن حقيقي.

What this suite protects:
  محمد جرّب /start أربع مرات ومفيش أي رد. الأسباب المحتملة كلها بتختبر هنا: توكن ناقص، import بيفشل،
  أو الـloop نفسه مش بيرد. السويت بيشغّل `python video_bot/bot.py` كعملية مستقلة على سيرفر Telegram مزيّف،
  وبيتأكد إن رسالة الترحيب وصلت فعلًا كـsendMessage.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
TOKEN = "123456:FAKE-TOKEN-for-test"
CHAT = 4242

SENT = []          # (method, params)
UPDATES = [[{      # أول getUpdates بيرجّع /start، وبعدها فاضي
    "update_id": 1,
    "message": {"message_id": 1, "date": 0, "chat": {"id": CHAT, "type": "private"},
                "from": {"id": CHAT, "is_bot": False, "first_name": "t"}, "text": "/start"},
}]]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # هادي
        pass

    def _reply(self, payload):
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        method = path.rsplit("/", 1)[-1]
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        params = {}
        try:
            if raw.startswith(b"{"):
                params = json.loads(raw.decode())
            else:
                params = {k: v[0] for k, v in urllib.parse.parse_qs(raw.decode()).items()}
        except Exception:
            params = {}
        SENT.append((method, params))
        if method == "getMe":
            return self._reply({"ok": True, "result": {"id": 1, "is_bot": True, "username": "nazzel_vid_bot"}})
        if method == "getUpdates":
            batch = UPDATES.pop(0) if UPDATES else []
            if not batch:
                time.sleep(0.2)
            return self._reply({"ok": True, "result": batch})
        if method == "sendChatAction":
            return self._reply({"ok": True, "result": True})
        return self._reply({"ok": True, "result": {"message_id": len(SENT)}})

    def do_GET(self):
        self._reply({"ok": True, "result": {"id": 1, "is_bot": True, "username": "nazzel_vid_bot"}})


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close(); return port


n = 0
def chk(name, cond, info=""):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else str(info)[:400])
    if not cond:
        sys.exit(1)


port = free_port()
server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()

work = tempfile.mkdtemp()

# في CI مفيش yt-dlp مثبّت، وmedia.py بيعمله import على مستوى الملف. بنحط بديل بسيط عشان البوت يقوم،
# والسويت مش بينزّل حاجة أصلًا فمش محتاج المحرك الحقيقي.
try:
    import yt_dlp  # noqa: F401
except Exception:
    stub = os.path.join(work, "stub")
    os.makedirs(os.path.join(stub, "yt_dlp", "networking"), exist_ok=True)
    open(os.path.join(stub, "yt_dlp", "__init__.py"), "w").write(
        "import types\n"
        "class YoutubeDL:\n"
        "    def __init__(self, *a, **k): pass\n"
        "    def __enter__(self): return self\n"
        "    def __exit__(self, *a): return False\n"
        "    def extract_info(self, *a, **k): return {}\n"
        "utils = types.SimpleNamespace(UnsupportedError=Exception, DownloadError=Exception)\n"
        "networking = types.SimpleNamespace(exceptions=types.SimpleNamespace(TransportError=Exception))\n"
    )
    open(os.path.join(stub, "yt_dlp", "networking", "__init__.py"), "w").write(
        "import types\n"
        "exceptions = types.SimpleNamespace(TransportError=Exception)\n")
    os.environ["PYTHONPATH"] = stub + os.pathsep + os.environ.get("PYTHONPATH", "")

env = dict(os.environ)
env.update({
    "TELEGRAM_BOT_TOKEN": TOKEN,
    "TG_API_URL": "http://127.0.0.1:%d" % port,
    "WORK_DIR": work,
    "KEEP_FILES": "1",
    # القايمة فاضية = البوت مقفول، فالسويت لازم تحدد الحساب المسموح زي الرن الحي.
    "ALLOWED_USERS": str(CHAT),
})
env.pop("COOKIES_FILE", None)

proc = subprocess.Popen([sys.executable, "video_bot/bot.py"], cwd=HERE, env=env,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

welcome = None
deadline = time.time() + 40
while time.time() < deadline:
    for method, params in list(SENT):
        if method == "sendMessage" and "أهلًا" in (params.get("text") or ""):
            welcome = params
            break
    if welcome: break
    if proc.poll() is not None: break
    time.sleep(0.3)

alive_after = proc.poll() is None
out = ""
try:
    proc.terminate(); proc.wait(timeout=10)
except Exception:
    proc.kill()
try:
    out = proc.stdout.read()[-1500:]
except Exception:
    pass
server.shutdown()

chk("البوت قرأ الإعدادات وبدأ من غير ما يقع", "getMe" in [m for m, _ in SENT], out)
chk("البوت سأل تليجرام عن التحديثات (اللوب شغال)", "getUpdates" in [m for m, _ in SENT], out)
chk("/start اترد عليه برسالة الترحيب", welcome is not None, out)
chk("سطر التشغيل بيقول على أي API البوت شغال وحد الإرسال",
    "سيرفر محلي" in out and "حد الإرسال" in out, out[-400:])
chk("والرد راح لنفس الشات", (welcome or {}).get("chat_id") in (str(CHAT), CHAT), welcome)
chk("البوت فضل شغال بعد الرد (مش خرج)", alive_after, out)
commands = [params for method, params in SENT if method == "setMyCommands"]
chk("البوت بيظبط قايمة الأوامر مع كل تشغيل (مش مرة بالإيد)", commands, [m for m, _ in SENT][:8])
listed = json.loads(commands[0]["commands"]) if commands else []
chk("/start أول أمر في القايمة", bool(listed) and listed[0]["command"] == "start", listed)
chk("وكل أمر في القايمة للبوت فعلاً بيعرفه",
    {item["command"] for item in listed} <= {"start", "help", "audio", "id", "ref"}, listed)
chk("والقايمة فيها وصف لكل أمر",
    all(item.get("description") for item in listed), listed)

chk("مفيش أي ذكر لكوكيز في الرد", "كوكيز" not in json.dumps(welcome or {}, ensure_ascii=False), welcome)

# نفس الرد من غير أي توكن لازم يفشل بسرعة وبوضوح (مش يفضل ساكت)
env2 = dict(env); env2.pop("TELEGRAM_BOT_TOKEN", None); env2["BOT_TOKEN"] = ""
p2 = subprocess.run([sys.executable, "video_bot/bot.py"], cwd=HERE, env=env2,
                    capture_output=True, text=True, timeout=60)
chk("من غير توكن البوت بيقف بكود فشل ورسالة واضحة", p2.returncode != 0 and "توكن" in (p2.stderr + p2.stdout), (p2.returncode, (p2.stdout + p2.stderr)[-300:]))

# ------------------------------------------------ سطر التشغيل الحي (record_start)
import subprocess as _sp  # noqa: E402

_env_local = dict(os.environ, TG_API_URL="http://127.0.0.1:8081")
_env_local.pop("STORE_TOKEN", None)
_out_local = _sp.run([sys.executable, "video_bot/record_start.py"], cwd=HERE, env=_env_local,
                     capture_output=True, text=True).stdout
chk("سطر التشغيل بيقول سيرفر محلي وحد 2000 لما العنوان محلي",
    "::notice::" in _out_local and "سيرفر محلي" in _out_local and "2000" in _out_local,
    _out_local[:300])
_env_pub = dict(os.environ)
_env_pub.pop("TG_API_URL", None)
_env_pub.pop("STORE_TOKEN", None)
_out_pub = _sp.run([sys.executable, "video_bot/record_start.py"], cwd=HERE, env=_env_pub,
                   capture_output=True, text=True).stdout
chk("وبيقول API عام وحد 50 لما مفيش عنوان محلي",
    "API عام" in _out_pub and "50" in _out_pub, _out_pub[:300])

_env_own = dict(_env_local, OWNER_ID=str(CHAT), BOT_TOKEN=env.get("TELEGRAM_BOT_TOKEN") or "123:abc")
_out_own = _sp.run([sys.executable, "video_bot/record_start.py"], cwd=HERE, env=_env_own,
                   capture_output=True, text=True).stdout
import hmac as _hmac  # noqa: E402
_fp = _hmac.new(("video-bot-fp:" + _env_own["BOT_TOKEN"]).encode(),
                str(CHAT).encode(), __import__("hashlib").sha256).hexdigest()[:12]
chk("سطر التشغيل بيقول إن صاحب البوت معروف ببصمة مش برقمه",
    "صاحب البوت معروف" in _out_own and _fp in _out_own and str(CHAT) not in _out_own,
    _out_own[:300])
_env_none = dict(_env_local)
_env_none.pop("OWNER_ID", None)
_out_none = _sp.run([sys.executable, "video_bot/record_start.py"], cwd=HERE, env=_env_none,
                    capture_output=True, text=True).stdout
_bot_src = open(os.path.join(HERE, "video_bot", "bot.py"), encoding="utf-8").read()
_rec_src = open(os.path.join(HERE, "video_bot", "record_start.py"), encoding="utf-8").read()
chk("البصمة في سطر التشغيل بنفس معادلة البوت (نفس مفتاح الـHMAC) فالرقمين يتطابقوا",
    '"video-bot-fp:"' in _bot_src and '"video-bot-fp:"' in _rec_src, "مفتاحين مختلفين")

chk("ومن غير OWNER_ID سطر التشغيل بيقول إنه مش متظبط",
    "صاحب البوت مش متظبط" in _out_none and "معروف" not in _out_none, _out_none[:300])

# ------------------------------------------------ OPEN_TO_ALL: مفيش سطر كدّاب، والمالك معروف
def _run_bot(extra, seconds=8):
    e = dict(env)
    e.update(extra)
    proc = subprocess.Popen([sys.executable, "video_bot/bot.py"], cwd=HERE, env=e,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(seconds)
    proc.terminate()
    try:
        return proc.communicate(timeout=10)[0] or ""
    except Exception:  # noqa: BLE001
        proc.kill()
        return proc.communicate()[0] or ""


_out_open = _run_bot({"OPEN_TO_ALL": "1", "OWNER_ID": str(CHAT), "ALLOWED_USERS": ""})
chk("OPEN_TO_ALL: مفيش سطر كدّاب إن البوت مقفول",
    "البوت مقفول" not in _out_open, _out_open[-400:])
chk("OPEN_TO_ALL + OWNER_ID: اللوج بيقول إن صاحب البوت معروف",
    "صاحب البوت معروف" in _out_open, _out_open[-400:])

_out_noowner = _run_bot({"OPEN_TO_ALL": "1", "OWNER_ID": "", "ALLOWED_USERS": ""})
chk("من غير OWNER_ID: البوت مايقولش إن كل حاجة تمام",
    "OWNER_ID مش متظبط" in _out_noowner and "صاحب البوت معروف" not in _out_noowner,
    _out_noowner[-400:])

# ------------------------------------------------ إعادة المحاولة لو الـPUT اتخانق على الsha
import importlib.util as _ilu  # noqa: E402
import json as _json  # noqa: E402
import urllib.error as _uerr  # noqa: E402

_spec = _ilu.spec_from_file_location("record_start_t", os.path.join(HERE, "video_bot", "record_start.py"))
_rs = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_rs)

_puts = []


class _Resp:
    def __init__(self, payload):
        self._b = _json.dumps(payload).encode()

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


_AUTHS = []


def _fake_urlopen(req, timeout=None):
    _AUTHS.append(req.get_header("Authorization") or "")
    if req.get_method() == "GET":
        return _Resp({"sha": "sha-%d" % len(_puts)})
    _puts.append(_json.loads(req.data.decode()))
    if len(_puts) == 1:
        raise _uerr.HTTPError(req.full_url, 409, "conflict", {}, None)
    return _Resp({})


_real_open = _rs.urllib.request.urlopen
_rs.urllib.request.urlopen = _fake_urlopen
_os_env = dict(os.environ, STORE_TOKEN="store-token-x", OWNER_ID="100000001", BOT_TOKEN="123:abc",
               GITHUB_SHA="deadbeefcafe", GITHUB_RUN_ID="1")
_saved_env = dict(os.environ)
os.environ.clear()
os.environ.update(_os_env)
try:
    _rc = _rs.main()
finally:
    _rs.urllib.request.urlopen = _real_open
    os.environ.clear()
    os.environ.update(_saved_env)

chk("لو الكتابة في الستور اتخانقت على الsha بيعيد المحاولة ويكتب", _rc == 0 and len(_puts) >= 2, _puts)
chk("والمحاولة التانية بتحمل الsha الجديد", len(_puts) >= 2 and _puts[-1].get("sha") != _puts[0].get("sha"), _puts)
chk("والكتابة بتروح بـSTORE_TOKEN مش بتوكن تيليجرام",
    _AUTHS and all(a == "Bearer store-token-x" for a in _AUTHS), _AUTHS)

print()
print("checks: %d, failed: 0" % n)
sys.stdout.flush()
os._exit(0)
