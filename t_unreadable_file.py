"""A file that cannot be read at all must be refused before any price screen and before any hold.
Live path: bot._prep_translate (the function every file service calls before pricing), real filetr, real store.
Fixtures are built here so the test does not depend on /tmp/files."""
import os, sys, json, types, shutil
os.environ.setdefault("TELEGRAM_TOKEN", "123:abc"); os.environ.setdefault("OWNER_ID", "5550669288")
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_TOKEN"] = ""; os.environ["STORE_REPO"] = ""
os.environ["STORE_LOCAL_DIR"] = "/tmp/store_unread"
shutil.rmtree("/tmp/store_unread", ignore_errors=True)

FAIL = []
def ok(cond, name, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  <- " + str(extra)) if extra and not cond else ""))
    if not cond: FAIL.append(name)

llm = types.ModuleType("llm")
class LLMError(Exception): pass
class CapacityError(Exception): pass
llm.LLMError = LLMError; llm.CapacityError = CapacityError
llm.ask = lambda *a, **k: "نص"; llm.health = lambda: {}; llm.on_wait = [None]
sys.modules["llm"] = llm
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, store as ST, commerce as C, filetr
C._cfg["v"] = None
cfg = json.loads(json.dumps(C.DEFAULT_CFG)); cfg["owner_test_mode"] = False
ST.put("config/commerce.json", cfg); ST.put("config/limits.json", {"per_hour": 0, "per_day": 0})
C._cfg["v"] = None
bot.RL_MAX = 10 ** 9; bot._stats_touch = lambda c, *a, **k: None; bot.register_user = lambda m: None
OUT = []
bot.tg = lambda m, **k: (OUT.append((m, k)) or {"ok": True, "result": {"message_id": len(OUT)}})
bot.sendfile = lambda *a, **k: True

D = "/tmp/fixtures_unread"; shutil.rmtree(D, ignore_errors=True); os.makedirs(D)
from pypdf import PdfWriter
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from PIL import Image
def mkpdf(path, pages=2, text=True):
    c = canvas.Canvas(path, pagesize=A4)
    for i in range(pages):
        if text: c.drawString(72, 720, "real text on page %d that can be read and counted" % i)
        c.showPage()
    c.save()
mkpdf(D + "/normal.pdf")
mkpdf(D + "/blank.pdf", 2, text=False)
Image.new("RGB", (1240, 1754), "white").save(D + "/scan.jpg", quality=70)
c = canvas.Canvas(D + "/scanned.pdf", pagesize=A4); c.drawImage(D + "/scan.jpg", 0, 0, width=A4[0], height=A4[1]); c.showPage(); c.save()
open(D + "/empty.pdf", "wb").close()
open(D + "/corrupt.pdf", "wb").write(os.urandom(3000))
w = PdfWriter(); w.add_blank_page(width=595, height=842); w.encrypt("secret")
with open(D + "/locked.pdf", "wb") as f: w.write(f)
open(D + "/empty.txt", "w").close()
open(D + "/normal.txt", "w").write("نص عادي " * 200)

def prep(name, mime="application/pdf"):
    path = os.path.join(D, name)
    bot.get_file = lambda msg: (path, mime)
    spec = {"msg": {"document": {"file_size": os.path.getsize(path), "mime_type": mime, "file_name": name}}}
    OUT.clear()
    okc = bot._prep_translate(660020, spec)
    msgs = [str(k.get("text", "")) for m, k in OUT if k.get("text")]
    return okc, msgs, spec

for name, mime in (("empty.pdf", "application/pdf"), ("corrupt.pdf", "application/pdf"),
                   ("locked.pdf", "application/pdf"), ("empty.txt", "text/plain")):
    okc, msgs, spec = prep(name, mime)
    ok(okc is False, "%s is refused" % name, (okc, msgs))
    ok(any("مش هيتخصم" in m or "بدون خصم" in m for m in msgs), "%s says nothing will be charged" % name, msgs)
    ok("_units" not in spec, "%s is never priced" % name, spec.get("_units"))

for name, mime in (("normal.pdf", "application/pdf"), ("scanned.pdf", "application/pdf"),
                   ("blank.pdf", "application/pdf"), ("normal.txt", "text/plain")):
    okc, msgs, spec = prep(name, mime)
    ok(okc is True, "%s is still accepted" % name, (okc, msgs))
    ok(bool(spec.get("_units")), "%s is priced as before" % name, spec.get("_units"))

print()
print("ALL UNREADABLE-FILE CHECKS PASSED" if not FAIL else ("FAILED: %d" % len(FAIL)))
sys.exit(1 if FAIL else 0)
