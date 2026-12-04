import os, re, sys, tempfile, types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("TELEGRAM_TOKEN", "test-token")
os.environ.setdefault("OWNER_ID", "1")
FAIL = []


def ok(cond, name, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  <- " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAIL.append(name)


# ---- a stand-in for the storage layer: the real one needs the live data directory
import unitpl
MEM = {}
fake = types.SimpleNamespace(ON=True, get=lambda p, d=None: MEM.get(p, d), put=lambda p, d: MEM.__setitem__(p, d))
unitpl.store = fake

# 1. no record at all -> the builder's own defaults (a missing template changes nothing)
d = unitpl.get("جامعة القاهرة")
ok(d == unitpl.DEFAULT, "no template falls back to the shipped defaults", d)

# 2. malformed and out-of-range values never reach the document builder
ok(unitpl.clean(None) == unitpl.DEFAULT, "clean(None) is the default")
ok(unitpl.clean({"margin_cm": 9, "size": "abc", "spacing": 99}) == unitpl.DEFAULT, "out-of-range values fall back")
c = unitpl.clean({"margin_cm": "3", "size": "16", "spacing": "1.3", "cover_lines": [" كلية الهندسة ", "", 3]})
ok(c["margin_cm"] == 3.0 and c["size"] == 16 and c["spacing"] == 1.3 and c["cover_lines"] == ["كلية الهندسة", "3"],
   "valid values are kept, blank cover lines dropped", c)

# 3. the same university written two ways finds one record
unitpl.save("جامعة القاهرة", {"margin_cm": 3.0, "size": 13, "spacing": 1.4, "cover_lines": ["كلية الهندسة"]})
a = unitpl.get("جامعة القاهرة")
b = unitpl.get(" جامعة القاهره  ")
ok(a["margin_cm"] == 3.0 and a["size"] == 13 and b == a, "save/get round-trip, spacing and spelling variants match", (a, b))
ok(unitpl.list_saved() == ["جامعة القاهرة"], "the saved list names it once", unitpl.list_saved())

# 4. the template actually reaches the built document
import docgen
META = {"title": "أثر الذكاء الاصطناعي على التعليم", "university": "جامعة القاهرة", "faculty": "كلية الهندسة",
        "student": "محمد", "year": "2026"}
SECS = [("المبحث الأول", "نص تجريبي للاختبار فقط. " * 3)]
d1 = tempfile.mkdtemp()
p1 = os.path.join(d1, "t.docx")
docgen.build_docx(p1, META, "مقدمة قصيرة للاختبار.", SECS, "خاتمة قصيرة للاختبار.", ["مرجع تجريبي"], tmpl=unitpl.get("جامعة القاهرة"))
from docx import Document
from docx.shared import Cm
doc = Document(p1)
s = doc.sections[0]
ok(abs(s.left_margin.cm - 3.0) < 0.02 and abs(s.top_margin.cm - 3.0) < 0.02, "margins follow the template",
   (s.left_margin.cm, s.top_margin.cm))
sizes = [r.font.size.pt for p in doc.paragraphs for r in p.runs if r.font.size]
ok(13 in sizes, "body font size follows the template", sorted(set(sizes)))
spac = [p.paragraph_format.line_spacing for p in doc.paragraphs if p.paragraph_format.line_spacing]
ok(any(abs(x - 1.4) < 0.01 for x in spac), "line spacing follows the template", sorted(set(spac)))
txt = "\n".join(p.text for p in doc.paragraphs)
ok("كلية الهندسة" in txt, "the template cover line is printed on the cover")

# 5. no template -> byte-identical defaults to before this change
p2 = os.path.join(d1, "t2.docx")
docgen.build_docx(p2, META, "مقدمة قصيرة للاختبار.", SECS, "خاتمة قصيرة للاختبار.", ["مرجع تجريبي"])
d2 = Document(p2)
ok(abs(d2.sections[0].left_margin.cm - 2.54) < 0.02, "no template keeps the 2.54 cm margin", d2.sections[0].left_margin.cm)
s2 = [r.font.size.pt for p in d2.paragraphs for r in p.runs if r.font.size]
ok(14 in s2 and 13 not in s2, "no template keeps the 14 pt body", sorted(set(s2)))

# 6. the pipeline asks for the template of the job's own university
import inspect, pipeline
src = inspect.getsource(pipeline.build)
ok("unitpl.get" in src and "tmpl=" in src, "the document build is given the job's university template")

# 7. storage off: reading still works, saving refuses instead of pretending
unitpl.store = types.SimpleNamespace(ON=False)
ok(unitpl.get("جامعة القاهرة") == unitpl.DEFAULT, "storage off returns the defaults")
try:
    unitpl.save("جامعة القاهرة", {"margin_cm": 3})
    ok(False, "storage off refuses to save")
except RuntimeError:
    ok(True, "storage off refuses to save")
unitpl.store = fake

# 8. the owner command exists and is owner-only
import bot
hs = inspect.getsource(bot.handle)
ok('text.startswith("/template")' in hs and "uid != OWNER" in hs, "the /template command is gated to the owner")
ok(callable(getattr(bot, "tmpl_cmd", None)), "the /template handler is wired")
unitpl.store = fake
MEM.clear()
bot.send = lambda cid, txt, **k: MEM.setdefault("_sent", []).append(txt)
bot.menu = lambda cid, *a, **k: MEM.setdefault("_sent", []).append("MENU")
bot.tmpl_cmd(7, "/template جامعة القاهرة | 2.8 | 15 | 1.6 | كلية الهندسة ; قسم الحاسب")
t = unitpl.get("جامعة القاهرة")
ok(t["margin_cm"] == 2.8 and t["size"] == 15 and t["spacing"] == 1.6 and len(t["cover_lines"]) == 2,
   "the owner command saves a template", t)
ok("2.80" in MEM["_sent"][-1] or "2.8" in MEM["_sent"][-1], "the owner sees the saved values back", MEM["_sent"][-1])

print("\n%s" % ("t_uni: PASS" if not FAIL else "t_uni: FAIL " + ", ".join(FAIL)))
sys.exit(1 if FAIL else 0)
