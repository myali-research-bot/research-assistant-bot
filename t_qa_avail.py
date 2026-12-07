import os, sys, json, time, re
os.environ["TELEGRAM_TOKEN"]="123:abc"; os.environ["OWNER_ID"]="1"
sys.path.insert(0, (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))) == 'testdata' else os.path.dirname(os.path.abspath(__file__))))
import bot, commerce as C, commerce_ui as CU
bot.RL_MAX = 10**9   # these suites press hundreds of buttons as one user; the limiter has its own suite (t_guard)
class Fake:
    ON=True
    def __init__(s): s.f={}; s.fail_create=0
    def create(s,p,d):
        if s.fail_create>0: s.fail_create-=1; return False
        if p in s.f: return "exists"
        s.f[p]=json.dumps(d); return True
    def get(s,p,default=None): return json.loads(s.f[p]) if p in s.f else default
    def put(s,p,d): s.f[p]=json.dumps(d); return True
    def delete(s,p): s.f.pop(p,None); return True
    def listdir(s,prefix): return [json.loads(v) for k,v in sorted(s.f.items()) if k.startswith(prefix+"/")]
F=Fake(); C.S=F; CU.store=F; C._cfg["v"]=None
F.put("config/limits.json", {"per_hour": 0, "per_day": 0})   # this suite presses dozens of requests as one user; the usage cap has its own check at the end
n=0
def chk(name,c,info=""):
    global n; n+=1; print(("PASS " if c else "FAIL ")+name, "" if c else info)
    if not c: sys.exit(1)
OUT=[]
def tg(m,**k):
    OUT.append((m,k)); return {"ok":True,"result":{"message_id":len(OUT)}}
bot.tg=tg; bot.register_user=lambda m:None; bot._stats_touch=lambda c,*a,**k:None
bot._state_save=lambda c:None; bot._state_load=lambda c:None
STARTED=[]; bot._start_item=lambda cid,item: STARTED.append((cid,item))
def texts(cid=None): return [k.get("text","") for m,k in OUT if m in("sendMessage","editMessageText") and (cid is None or str(k.get("chat_id"))==str(cid))]
def last(cid): t=texts(cid); return t[-1] if t else ""
def btns(cid):
    for m,k in reversed(OUT):
        if m in("sendMessage","editMessageText") and str(k.get("chat_id"))==str(cid) and k.get("reply_markup"):
            return [b["callback_data"] for r in json.loads(k["reply_markup"])["inline_keyboard"] for b in r]
    return []
def clear(): OUT.clear(); STARTED.clear()
def cb(cid,data): bot.on_callback({"id":None,"message":{"chat":{"id":cid},"message_id":1},"data":data})
def msg(cid,text="",**kw):
    m={"chat":{"id":cid},"from":{"id":cid},"message_id":50,"text":text}; m.update(kw); bot.handle(m)
def run_started(ok=True, builder=None):
    cid,item=STARTED.pop(0)
    bot.active[cid]={}
    def b(c,spec): CU.OUTCOME[c]=ok
    bot.BUILDERS[item["fn"]]=builder or b
    bot._exec_item(cid,item); bot.active.pop(cid,None)

OWN=1
bot.OWNER=1; bot.pipeline.classify=lambda *a,**k:{}
bot.store=F
RES={"ok":0,"n":0}
def t(name,f,times=10):
    ok=0;bad=[]
    for i in range(times):
        bot.active.clear(); bot.QUEUE.clear(); bot.ASTART.clear(); bot.HEAVY_ACT[0]=0; clear()
        try: r=f(i)
        except Exception as e: r="EXC "+repr(e)[:90]
        if r is True: ok+=1
        else: bad.append(r)
    RES["ok"]+=ok; RES["n"]+=times
    print(("PASS " if ok==times else "FAIL ")+f"{name}: {ok}/{times}", bad[:1] if bad else "")
def user(i): c=3000+i; CU.set_role(c,"s"); return c
def crash(i):
    c=user(i); bot.BUILDERS["quiz"]=lambda cid,spec: (_ for _ in ()).throw(RuntimeError("boom"))
    bot.start_or_queue(c,"quiz",{},"q1"); bot.start_or_queue(c,"quiz",{},"q2")
    cid,item=STARTED.pop(0); bot._exec_item(cid,item)
    # crash must free the chat, tell the user, and start the queued one
    return (c not in bot.active or any(s[0]==c for s in STARTED)) and bool(texts(c)) and any(s[0]==c and s[1]["label"]=="q2" for s in STARTED) or ("crash left chat stuck",bot.active,STARTED,texts(c)[-2:])
t("a crashing job frees the chat, tells the user, and the queued request starts", crash)
def reap(i):
    c=user(i); bot.start_or_queue(c,"quiz",{},"a"); bot.start_or_queue(c,"quiz",{},"b"); STARTED.clear()
    bot.ASTART[c]=time.time()-bot.STUCK_SECS-5; bot._reap_stuck()
    return (any(s[0]==c and s[1]["label"]=="b" for s in STARTED)) or ("not reaped",bot.active,STARTED)
t("a hung job (past the limit) is reaped and the queue moves", reap)
def notreap(i):
    c=user(i); bot.start_or_queue(c,"quiz",{},"a"); bot.ASTART[c]=time.time()-60; bot._reap_stuck()
    return c in bot.active
t("a healthy running job is NOT reaped", notreap)
def flood(i):
    c=user(i); bot.start_or_queue(c,"quiz",{},"first")
    for k in range(bot.QMAX+6): bot.start_or_queue(c,"quiz",{},f"x{k}")
    return len(bot.QUEUE.get(c,[]))==bot.QMAX and any("الطابور وصل" in x for x in texts(c)) or ("queue",len(bot.QUEUE.get(c,[])))
t("flooding one user fills only that user's queue to the limit, with a notice", flood)
def per_user(i):
    a,b=user(i),user(i+50); bot.start_or_queue(a,"quiz",{},"a1")
    for k in range(bot.QMAX+3): bot.start_or_queue(a,"quiz",{},f"a{k}")
    STARTED.clear(); bot.start_or_queue(b,"quiz",{},"b1")
    return any(s[0]==b for s in STARTED) or "another user was blocked by the flood"
t("one user's flood does not block another user", per_user)
def heavy(i):
    a,b=user(i),user(i+50); hf=sorted(bot.HEAVY_FNS)[0]
    bot.start_or_queue(a,hf,{"_paid":True},"A"); bot.start_or_queue(b,hf,{"_paid":True},"B")   # already paid: the price screen is not what is being tested here
    started_b=any(s[0]==b for s in STARTED)
    bot.BUILDERS[hf]=lambda cid,spec: None
    cid,item=STARTED.pop(0); bot.active.pop(cid,None); bot._exec_item(cid,item)
    return (not started_b) and any(s[0]==b for s in STARTED) or ("heavy slot",started_b,STARTED)
t("only one heavy job runs at a time; the next user starts when it ends (HEAVY_MAX=%d)"%bot.HEAVY_MAX, heavy)
def qpersist(i):
    c=user(i); bot.start_or_queue(c,"quiz",{},"a"); bot.start_or_queue(c,"quiz",{},"b"); bot.start_or_queue(c,"quiz",{},"c")
    before=[x["label"] for x in bot.QUEUE.get(c,[])]
    bot.QUEUE.clear(); bot.active.clear(); STARTED.clear()
    bot.resume_queues()
    started=[s[1]["label"] for s in STARTED if s[0]==c]
    return before==["b","c"] and started[:1]==["b"] or ("queue lost after restart",before,started)
t("queued requests survive a restart and resume in order", qpersist)
def capcheck(i):
    c=user(i)
    F.put("config/limits.json", {"per_hour": 2, "per_day": 0}); F.delete("usage/%d.json" % c)
    try:
        bot.start_or_queue(c,"quiz",{},"n1"); bot.start_or_queue(c,"quiz",{},"n2")
        STARTED.clear(); bot.start_or_queue(c,"quiz",{},"n3")
        refused = (not any(s[0]==c for s in STARTED)) and any("وصلت لحد" in x for x in texts(c))
        # the same request again is a re-run: allowed, and it does not use up the cap
        clear(); bot.start_or_queue(c,"quiz",{},"n2")
        rerun_ok = (not any("وصلت لحد" in x for x in texts(c))) and (
            any(s[0]==c for s in STARTED) or any(x.get("label")=="n2" for x in bot.QUEUE.get(c,[])))
        owner_ok = bot.usage_check(bot.OWNER) is None
        return (refused and rerun_ok and owner_ok) or ("cap",refused,rerun_ok,owner_ok,texts(c)[-2:])
    finally:
        F.put("config/limits.json", {"per_hour": 0, "per_day": 0}); F.delete("usage/%d.json" % c)
t("the hourly cap refuses the request after it, allows a re-run of it, and never limits the owner", capcheck)
print(f"TOTAL {RES['ok']}/{RES['n']}", "ALL PASS" if RES["ok"]==RES["n"] else "FAILURES")
