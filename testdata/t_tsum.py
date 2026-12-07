import os, sys, json, time, tempfile
os.environ["TELEGRAM_TOKEN"]="123:abc"; os.environ["OWNER_ID"]="1"
os.environ["NO_SELF_UPDATE"]="1"; os.environ["STORE_LOCAL_DIR"]=tempfile.mkdtemp()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the code lives one folder up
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
def btns(k): return [(b["text"],b["callback_data"]) for r in json.loads(k["reply_markup"])["inline_keyboard"] for b in r]
def cb(c,d): bot.on_callback({"id":None,"message":{"chat":{"id":c},"message_id":1},"data":d})
U=500; V=501
CALLS=[]
def fake(prompt, **k):
    CALLS.append(prompt); return "ناتج:" + str(len(CALLS))
bot.llm.ask=fake
LONG=("المحاضرة عن قواعد البيانات. " * 40)
def wait(cond,t=15):
    s=time.time()
    while time.time()-s<t:
        if cond(): return True
        time.sleep(0.1)
    return False
# save + buttons
tid=bot.tr_save(U,LONG); chk("transcript saved", bool(tid))
chk("short text is not kept", bot.tr_save(U,"قصير") is None)
OUT.clear(); bot.tr_buttons(U,tid); b=btns(lastk(U)); ds=[d for _t,d in b if d.startswith("ts:")]
chk("three buttons with the exact names", [t for t,_d in b][:3]==["📝 تلخيص","📌 فهمني المطلوب","⭐ المهم بس"], b)
chk("callback data under 64 bytes", all(len(d.encode())<=64 for _t,d in b))
# press summary
OUT.clear(); cb(U,ds[0]); chk("summary produced", wait(lambda: any("ناتج:1" in k.get("text","") for m,k in OUT if m in("sendMessage","editMessageText"))), [k.get("text","")[:40] for m,k in OUT])
chk("one model call", len(CALLS)==1 and "5 إلى 6 أسطر" in CALLS[0])
chk("original transcript untouched", bot._tr_get(U,tid)["text"]==LONG.strip())
wait(lambda: U not in bot.active)
# press again: cached, no new call (wait past the 0.7 s double-tap window: a real second press comes later)
OUT.clear(); time.sleep(1.0); cb(U,ds[0]); chk("second press returns saved result", any("محفوظ" in k.get("text","") and "ناتج:1" in k.get("text","") for m,k in OUT if m=="sendMessage"))
chk("second press makes no model call", len(CALLS)==1)
# other modes use own prompt
OUT.clear(); cb(U,ds[1]); wait(lambda: len(CALLS)==2); wait(lambda: U not in bot.active); chk("required-tasks prompt", "المهام" in CALLS[1])
OUT.clear(); cb(U,ds[2]); wait(lambda: len(CALLS)==3); wait(lambda: U not in bot.active); chk("key-points prompt", "النقاط المهمة" in CALLS[2])
# another user cannot read it
OUT.clear(); cb(V,ds[0]); chk("another user cannot open it", any("اتمسح" in k.get("text","") for m,k in OUT if m=="sendMessage") and len(CALLS)==3)
# expiry
d=store.get(f"tr/{U}.json"); d["items"][0]["ts"]=time.time()-8*86400; store.put(f"tr/{U}.json",d)
OUT.clear(); time.sleep(1.0); cb(U,ds[0]); chk("after 7 days it is gone, honestly said", any("اتمسح" in k.get("text","") and "٧" in k.get("text","") for m,k in OUT if m=="sendMessage"), [k.get("text") for m,k in OUT])
chk("sweep deletes expired", bot.tr_sweep()>=1 and store.get(f"tr/{U}.json") is None)
# long transcript is chunked
HUGE="كلمة جديدة هنا. "*9000; tid2=bot.tr_save(U,HUGE); n0=len(CALLS)
OUT.clear(); cb(U,f"ts:k:{tid2}"); wait(lambda: len(CALLS)>n0+2); wait(lambda: U not in bot.active)
chk("long transcript: chunk notes + one merge", len(CALLS)-n0>=3 and "ملاحظات" in CALLS[-1], len(CALLS)-n0)
# keep only 3
for i in range(5): bot.tr_save(U,f"محاضرة {i} "*100)
chk("only 3 transcripts kept", len(store.get(f"tr/{U}.json")["items"])==3)
# model failure: nothing cached, honest message
def boom(p,**k): raise bot.llm.LLMError("x")
bot.llm.ask=boom; tid3=bot.tr_save(V,LONG); OUT.clear(); cb(V,f"ts:s:{tid3}"); wait(lambda: V not in bot.active)
chk("failure leaves no cached summary", not (bot._tr_get(V,tid3).get("sums")))
chk("failure does not leave a stuck key", (V,tid3,"s") not in bot._TSUM_RUN)
bot.llm.ask=fake; OUT.clear(); time.sleep(1.0); cb(V,f"ts:s:{tid3}"); chk("retry after failure works", wait(lambda: any("ناتج" in k.get("text","") for m,k in OUT if m in("sendMessage","editMessageText"))))
print("ALL PASS",n)
