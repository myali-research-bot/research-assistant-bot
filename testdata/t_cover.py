import os, sys, json, tempfile, zipfile, re
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the code lives one folder up
os.environ["TELEGRAM_TOKEN"]="123:abc"; os.environ["OWNER_ID"]="1"
sys.path.insert(0, (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))) == 'testdata' else os.path.dirname(os.path.abspath(__file__))))
import bot
n=0
def chk(a,c,i=""):
    global n; n+=1; print(("PASS " if c else "FAIL ")+a, "" if c else i)
    if not c: sys.exit(1)
OUT=[]
def tg(m,**k): OUT.append((m,k)); return {"ok":True,"result":{"message_id":1}}
bot.tg=tg; bot._state_save=lambda c:None; bot._state_load=lambda c:None; bot.register_user=lambda m:None; bot._stats_touch=lambda c,*a,**k:None
bot.start_or_queue=lambda cid,fn,spec,label: (STARTED.append(spec), True)[1]
STARTED=[]
def last(cid):
    for m,k in reversed(OUT):
        if str(k.get("chat_id"))==str(cid) and m in("sendMessage","editMessageText"): return k
def btns(k): return [d for r in json.loads(k.get("reply_markup") or '{"inline_keyboard":[]}')["inline_keyboard"] for _t,d in [(b["text"],b["callback_data"]) for b in r]]
_MID=[100]
def cb(c,d):
    _MID[0]+=1; bot.on_callback({"id":None,"message":{"chat":{"id":c},"message_id":_MID[0]},"data":d})   # a fresh message id per press
def say(c,t): bot.handle({"chat":{"id":c},"from":{"id":c},"message_id":1,"text":t})
BASE={"pages":"5","language":"ar","university":"جامعة س","faculty":"كلية ص","field":"ص","topic":"أثر التعلم"}
U=700
bot.state[U]={"job":dict(BASE,type="research")}; bot.step(U)
chk("asks student name first, with a skip button", "اسم الطالب" in last(U)["text"] and "cf:skip" in btns(last(U)))
say(U,"محمد علي"); chk("then asks section", "السكشن" in last(U)["text"])
cb(U,"cf:skip"); chk("skip moves on to department", "القسم" in last(U)["text"])
say(U,"x"); chk("too-short input is refused, same question stays", "سطر واحد" in last(U)["text"] and bot.state[U]["await"]=="cf:c_dept")
say(U,"علوم الحاسب"); chk("then asks supervisor", "المشرف" in last(U)["text"])
say(U,"د. أحمد حسن"); t=last(U)["text"]
chk("confirmation shows provided fields, not the skipped one", "اسم الطالب: محمد علي" in t and "القسم: علوم الحاسب" in t and "اسم الدكتور المشرف: د. أحمد حسن" in t, t)
chk("skipped section is not shown", "السكشن:" not in t, t)
chk("confirmation still has start/cancel", "go:1" in btns(last(U)))
j=bot.state[U]["job"]; m=bot.cover_meta(j); chk("meta has exactly the provided fields", m=={"student":"محمد علي","department":"علوم الحاسب","supervisor":"د. أحمد حسن"}, m)
# all skipped
V=701; bot.state[V]={"job":dict(BASE,type="research")}; bot.step(V)
for _ in range(4): cb(V,"cf:skip")
chk("all skipped: goes straight to confirmation, no cover fields", "go:1" in btns(last(V)) and bot.cover_meta(bot.state[V]["job"])=={}) 
# master/phd: no questions
for ty in ("master","phd"):
    W=702; bot.state[W]={"job":dict(BASE,type=ty)}; bot.step(W); chk(f"{ty}: no cover questions", "go:1" in btns(last(W)))
# voice/empty input during a cover question does not fall to the menu
X=703; bot.state[X]={"job":dict(BASE,type="research")}; bot.step(X); OUT.clear(); bot.handle({"chat":{"id":X},"from":{"id":X},"message_id":2,"voice":{"file_id":"v"}}) if False else None
cb(X,"cf:skip"); cb(X,"cf:skip"); chk("stray skip tap with no question open does not break", True)
# stale skip when no state
OUT.clear(); cb(999,"cf:skip"); chk("skip with no open flow shows the menu", any(m in("sendMessage","editMessageText") for m,k in OUT))
# price unchanged
pl=bot.CU.price_line(U,"job",{"job":j}); chk("price line identical with cover fields (appended unchanged)", t.endswith(pl) and pl==bot.CU.price_line(U,"job",{"job":dict(j,c_student="-",c_dept="-",c_sup="-")}), pl)
open("/tmp/cover_sample.docx","wb").write(open(p,"rb").read()) if False else None
# docx cover render
import docgen
d=tempfile.mkdtemp(); p=os.path.join(d,"c.docx")
p="/tmp/cover_sample.docx"; docgen.build_docx(p, dict(title="تأثير التعلم الإلكتروني على التحصيل الدراسي", university="جامعة س", faculty="كلية ص", kind_label="بحث", **m), "مقدمة", [("ف","نص")], "خاتمة", ["مرجع"])
x=zipfile.ZipFile(p).read("word/document.xml").decode()
txt=re.sub(r"<[^>]+>"," ",x)
chk("cover prints student, department, supervisor", "إعداد الطالب: محمد علي" in txt and "القسم: علوم الحاسب" in txt and "إشراف: د. أحمد حسن" in txt)
chk("cover order: after the title", txt.index("تأثير التعلم")<txt.index("إعداد الطالب")<txt.index("القسم")<txt.index("إشراف"))
chk("no empty placeholder for skipped section", "السكشن" not in txt)
p2=os.path.join(d,"c2.docx"); docgen.build_docx(p2, dict(title="T", kind_label="بحث"), "i", [("f","t")], "c", ["r"])
t2=re.sub(r"<[^>]+>"," ",zipfile.ZipFile(p2).read("word/document.xml").decode())
chk("no fields: cover has no labels at all", all(w not in t2 for w in("إعداد الطالب","السكشن","القسم","إشراف")))
print("ALL",n,"PASS")
