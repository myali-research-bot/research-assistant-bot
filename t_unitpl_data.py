import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("TELEGRAM_TOKEN", "test-token")
os.environ.setdefault("OWNER_ID", "1")
FAIL = []


def ok(cond, name, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  <- " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAIL.append(name)


import unitpl
from unitpl_builtin import BUILTIN

META = {"title": "أثر الذكاء الاصطناعي على التعليم الجامعي", "student": "محمد علي", "year": "2026",
        "university": "", "faculty": "كلية الهندسة"}
SECS = [("المبحث الأول: الإطار النظري", "نص تجريبي للاختبار فقط. " * 3)]

# 1. every university in the data file is safe: no field marked unverified ever carries a non-default value
UNTIL_VERIFIED = {"margin_cm": 2.54, "size": 14, "spacing": 1.5, "cover_lines": [], "section_order": []}
for name, raw in BUILTIN.items():
    t = unitpl.get(name)
    bad = [f for f in t.get("unverified", [])
           if t.get(f, UNTIL_VERIFIED.get(f)) != UNTIL_VERIFIED.get(f, unitpl.DEFAULT.get(f))]
    ok(not bad, "%s: nothing unverified is presented as a value" % name, bad)
    ok(bool(t.get("source")), "%s: carries the document it came from" % name, t.get("source"))
    ok(bool(t.get("unverified")), "%s: says what it does not know" % name)

# 2. a template with a verified size uses it, and the rest stays at the default
asu = unitpl.get("جامعة عين شمس")
ok(asu["size"] == 13, "Ain Shams: the stated body size is applied", asu["size"])
ok(asu["margin_cm"] == unitpl.DEFAULT["margin_cm"] and asu["spacing"] == unitpl.DEFAULT["spacing"],
   "Ain Shams: the margins the document contradicts itself about are not applied", (asu["margin_cm"], asu["spacing"]))
ok("٣ سم" in asu.get("notes", "") or "هوامش" in asu.get("notes", ""), "Ain Shams: the contradiction is written down", asu.get("notes"))

# 3. Zagazig: verified administrative facts only, layout untouched
zag = unitpl.get("جامعة الزقازيق")
ok(zag["margin_cm"] == unitpl.DEFAULT["margin_cm"] and zag["size"] == unitpl.DEFAULT["size"]
   and zag["spacing"] == unitpl.DEFAULT["spacing"] and zag["cover_lines"] == [],
   "Zagazig: the layout is untouched", zag)
ok(len(zag.get("registration_requirements") or []) >= 3, "Zagazig: the verified registration requirements are kept",
   zag.get("registration_requirements"))
ok("غير متحقق" in unitpl.describe("جامعة الزقازيق"), "Zagazig: the owner sees it is unverified")

# 4. every filled template renders a real document, and the document carries the applied values
import docgen
from docx import Document
for name in BUILTIN:
    t = unitpl.get(name)
    d = tempfile.mkdtemp()
    p = os.path.join(d, "t.docx")
    try:
        docgen.build_docx(p, dict(META, university=name), "مقدمة قصيرة للاختبار.", SECS, "خاتمة قصيرة للاختبار.",
                          ["مرجع تجريبي"], tmpl=t)
        doc = Document(p)
        s = doc.sections[0]
        margins_ok = abs(s.left_margin.cm - t["margin_cm"]) < 0.02 and abs(s.top_margin.cm - t["margin_cm"]) < 0.02
        sizes = [r.font.size.pt for para in doc.paragraphs for r in para.runs if r.font.size]
        ok(margins_ok, "%s: renders with its margins" % name, (s.left_margin.cm, t["margin_cm"]))
        ok(t["size"] in sizes, "%s: renders with its body size" % name, sorted(set(sizes)))
    except Exception as e:
        ok(False, "%s: renders a document" % name, repr(e))

# 5. a university nobody has researched is unchanged
ok(unitpl.get("جامعة المنصورة") == unitpl.DEFAULT, "an unresearched university gets exactly the old defaults")
ok(unitpl.get("") == unitpl.DEFAULT, "and no name gets the defaults")

print("\n%s" % ("t_unitpl_data: PASS" if not FAIL else "t_unitpl_data: FAIL " + ", ".join(FAIL)))
sys.exit(1 if FAIL else 0)
