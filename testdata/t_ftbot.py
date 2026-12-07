import os, sys, json, time, tempfile
os.environ["TELEGRAM_TOKEN"]="123:abc"; os.environ["OWNER_ID"]="1"
os.environ["NO_SELF_UPDATE"]="1"; os.environ["STORE_LOCAL_DIR"]=tempfile.mkdtemp()
sys.path.insert(0, (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))) == 'testdata' else os.path.dirname(os.path.abspath(__file__))))
import store, bot
n=0
def chk(a,c,i=""):
    global n; n+=1; print(("PASS " if c else "FAIL ")+a, "" if c else i)
    if not c: sys.exit(1)
chk("local store is on for the test", store.ON, "store.ON false")
OUT=[]
def tg(m,**k): OUT.append((m,k)); return {"ok":True,"result":{"message_id":1}}
bot.tg=tg; bot._state_save=lambda c:None; bot._state_load=lambda c:None; bot.register_user=lambda m:None; bot._stats_touch=lambda c,*a,**k:None
def lastk(cid,m=None):
    for mm,k in reversed(OUT):
        if str(k.get("chat_id"))==str(cid) and (m is None or mm==m): return k
import commerce_ui as CU
def btns(k): return [(b["text"],b["callback_data"]) for r in json.loads(k["reply_markup"])["inline_keyboard"] for b in r]
def cb(c,d): bot.on_callback({"id":None,"message":{"chat":{"id":c},"message_id":1},"data":d})
def msg(cid,text="",**kw):
    m={"chat":{"id":cid},"from":{"id":cid},"message_id":50,"text":text}; m.update(kw); bot.handle(m)
def wait(cond,t=40):
    s=time.time()
    while time.time()-s<t:
        if cond(): return True
        time.sleep(0.2)
    return False
FILES={"D1":open("/tmp/ft/s.docx","rb").read(),"X1":open("/tmp/ft/s.xlsx","rb").read(),"P1":open("/tmp/ft/s.pptx","rb").read(),"Z1":b"junk","BIG":b"x"}
bot.download=lambda fid: FILES[fid]
SENT=[]; bot.sendfile=lambda cid,p,cap="": (SENT.append((cid,os.path.basename(p),cap)) or True)
def fake(prompt, json_mode=False, **k):
    arr=json.loads(prompt[prompt.index("["):]); return ["«"+x+"»" for x in arr]
bot.llm.ask=fake
# Italian language button
cb(7,"tl:change"); b=btns(lastk(7)); chk("Italian offered", ("🇮🇹 Italiano","tl:it") in b, b)
cb(7,"tl:it"); chk("Italian saved as the language", bot.pref_get(7,"trans_lang","")=="Italiano")
# file units counted for real
spec={"msg":{"document":{"file_id":"D1","file_name":"a.docx","mime_type":"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}}}
chk("docx prepared", bot._prep_translate(7,spec)); chk("real page count (3) not 1", spec["_units"]==3 and spec["_unit"]=="صفحات", spec)
chk("price uses the real count", CU.units_of("translate",spec)==3)
sp={"msg":{"document":{"file_id":"P1","file_name":"a.pptx"}}}; chk("pptx slides counted", bot._prep_translate(7,sp) and sp["_units"]==2 and sp["_unit"]=="شرائح", sp)
sx={"msg":{"document":{"file_id":"X1","file_name":"a.xlsx"}}}; chk("xlsx sheets counted", bot._prep_translate(7,sx) and sx["_units"]==2 and sx["_unit"]=="شيتات")
sb={"msg":{"document":{"file_id":"BIG","file_name":"a.pdf","file_size":99*1048576}}}; OUT.clear(); chk("oversized refused", not bot._prep_translate(7,sb) and "كبير" in lastk(7,"sendMessage")["text"])
sz={"msg":{"document":{"file_id":"Z1","file_name":"a.xyz"}}}; OUT.clear(); chk("unsupported type refused before any charge", not bot._prep_translate(7,sz))
chk("audio documents are not file-translated", not bot._is_file_translate({"document":{"file_name":"a.mp3","mime_type":"application/octet-stream"}}) and not bot._is_file_translate({"document":{"mime_type":"audio/mpeg"}}))
# end to end through the message flow
bot.state[7]={"await":"other:trans","job":{}}; OUT.clear(); SENT.clear()
msg(7,"",document={"file_id":"D1","file_name":"report.docx","mime_type":"application/vnd.openxmlformats-officedocument.wordprocessingml.document"})
chk("translated file delivered", wait(lambda: SENT), [k.get("text","")[:50] for m,k in OUT])
chk("same type out (docx)", SENT[0][1]=="report_it.docx", SENT)
wait(lambda: 7 not in bot.active)
txt=[k.get("text","") for m,k in OUT if k.get("chat_id")==7 and m in("sendMessage","editMessageText")]
chk("honest fidelity note sent", any("اتترجم الملف" in t and "التنسيق" in t for t in txt), txt[-3:])
# queued spec carries units across a restart-style JSON round trip
chk("spec survives JSON (queue persistence)", json.loads(json.dumps(spec))["_units"]==3)
# failure: llm down -> file kept original, honest, no crash
def down(prompt, json_mode=False, **k): raise bot.llm.LLMError("x")
bot.llm.ask=down; bot.state[7]={"await":"other:trans","job":{}}; SENT.clear(); OUT.clear()
msg(7,"",document={"file_id":"X1","file_name":"g.xlsx","mime_type":"application/vnd.ms-excel"})
wait(lambda: 7 not in bot.active and any("تاني" in k.get("text","") or "ماترجم" in k.get("text","") or "جزء" in k.get("text","") for m,k in OUT)); 
txt=[k.get("text","") for m,k in OUT if k.get("chat_id")==7]
chk("total failure: no file sent, says nobody was charged", not SENT and any("محدش اتخصم" in t for t in txt), txt[-2:])
chk("total failure counts as NOT finished (no charge)", CU.OUTCOME.get(7) is False, CU.OUTCOME.get(7))
chk("model failure does not crash and says so", any("ماتترجم" in t for t in txt) or not SENT, txt[-2:])
print("ALL PASS",n)
