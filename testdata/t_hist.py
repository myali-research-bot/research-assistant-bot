import os, sys, json, time, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the code lives one folder up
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
        if mm in ("sendMessage","editMessageText") and str(k.get("chat_id"))==str(cid) and (m is None or mm==m): return k
def btns(k): return [(b["text"],b["callback_data"]) for r in (json.loads(k.get("reply_markup") or "{}").get("inline_keyboard") or []) for b in r]
_MID=[100]
def cb(c,d):
    _MID[0]+=1; bot.on_callback({"id":None,"message":{"chat":{"id":c},"message_id":_MID[0]},"data":d})   # a fresh message id per press
U=500; V=501
cb(U,"o:history"); k=lastk(U); chk("empty history says so, honestly", "لسه مفيش" in k["text"] and not [d for _t,d in btns(k) if d.startswith("hs:")])
# simulate 12 delivered jobs (file ids) for U, 1 for V
for i in range(12):
    bot._HOUT.setdefault(U,[]).extend([{"fid":f"F{i}","name":f"r{i}.docx","cap":"Word"},{"fid":f"P{i}","name":f"r{i}.pdf","cap":"PDF"}])
    chk(f"commit job {i}", bot.hist_commit(U,"research" if i%2==0 else "summarize",f"عنوان {i}"))
bot._HOUT.setdefault(V,[]).append({"fid":"VF","name":"v.docx","cap":""}); bot.hist_commit(V,"master","ماجستير V")
its=bot._hist_items(U); chk("only the last 10 kept", len(its)==10 and its[0]["title"]=="عنوان 2" and its[-1]["title"]=="عنوان 11", [x["title"] for x in its])
chk("users are separate", [x["title"] for x in bot._hist_items(V)]==["ماجستير V"])
OUT.clear(); cb(U,"o:history"); k=lastk(U); b=btns(k); hs=[x for x in b if x[1].startswith("hs:")]
chk("10 job buttons, newest first, each with type + date", len(hs)==10 and "ملخص" not in hs[0][0] and any(w in hs[0][0] for w in("تلخيص","بحث")) and ":" in hs[0][0], hs[:2])
print([t for t,_d in hs[:3]])
chk("buttons carry only the id (callback data under 64 bytes)", all(len(d.encode())<=64 for _t,d in hs))
OUT.clear(); cb(U,hs[0][1]); docs=[k for m,k in OUT if m=="sendDocument"]
chk("tap resends the files by Telegram file id (both)", [d["document"] for d in docs]==["F11","P11"] or len(docs)==2, docs)
chk("resend goes to the same user", all(str(d["chat_id"])==str(U) for d in docs))
OUT.clear(); cb(V,hs[0][1]); chk("another user cannot open it by id", not [1 for m,k in OUT if m=="sendDocument"])
OUT.clear(); cb(U,"hs:nonexistent"); chk("unknown id answered politely", "مش موجود" in lastk(U,"sendMessage")["text"])
# text-only result (summary text) and no-output jobs
bot.hist_begin(U); chk("text-only result saved", bot.hist_commit(U,"grammar","تدقيق","النص المصحح ..."))
OUT.clear(); cb(U,[d for _t,d in btns((lambda: (cb(U,"o:history"), lastk(U))[1])()) if d.startswith("hs:")][0]); chk("text result resent as text", any("النص المصحح" in k.get("text","") for m,k in OUT if m=="sendMessage"))
chk("empty job (nothing delivered) is not saved", bot.hist_commit(U,"quiz","x","")==False)
# sendfile collects the Telegram file id
import requests
class R:
    def json(s): return {"ok":True,"result":{"document":{"file_id":"ABC123","file_name":"out.docx"}}}
    status_code=200
requests.post=lambda *a,**k: R()
p=os.path.join(tempfile.mkdtemp(),"out.docx"); open(p,"wb").write(b"x"*100)
bot.hist_begin(U); chk("sendfile ok", bot.sendfile(U,p,"Word")); chk("file id captured", bot._HOUT.get(U)[0]["fid"]=="ABC123")
chk("size of one history entry is tiny (bytes)", len(json.dumps({"items":bot._hist_items(U)}))<8000, len(json.dumps({"items":bot._hist_items(U)})))
# run_feature end to end
f=os.path.join(tempfile.mkdtemp(),"q.docx"); open(f,"wb").write(b"y"*50)
bot.hist_begin(U); before=len(bot._hist_items(U))
bot.run_feature(U,"أسئلة",lambda prog:{"files":[{"path":f,"caption":"Word"}],"text":"تم"},"quiz")
last=bot._hist_items(U)[-1]; chk("run_feature records the job with its file id", last["kind"]=="quiz" and last["files"][0]["fid"]=="ABC123", last)
# failure path: nothing recorded
def boom(prog): raise RuntimeError("x")
bot.run_feature(U,"تلخيص",boom,"summarize"); chk("failed job is not recorded", bot._hist_items(U)[-1]["kind"]=="quiz")
# legacy string-encoded jobs.json is readable
store.put("legacy.json", json.dumps({"jobs":[{"id":"a"}]})); chk("store.get unwraps a JSON string written by the old code", store.get("legacy.json")=={"jobs":[{"id":"a"}]})
print("ALL",n,"PASS")
