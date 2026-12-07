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

import threading
bot.OWNER=OWN=1; RES={"ok":0,"n":0}
CU.set_role(0,"s")
def t(name,f,times=10):
    ok=0;bad=[]
    for i in range(times):
        clear()
        try: r=f(i)
        except Exception as e: r="EXC "+repr(e)[:90]
        if r is True: ok+=1
        else: bad.append(r)
    RES["ok"]+=ok; RES["n"]+=times
    print(("PASS " if ok==times else "FAIL ")+f"{name}: {ok}/{times}", bad[:1] if bad else "")
def race(fn,n=6):
    ths=[threading.Thread(target=fn) for _ in range(n)]
    [x.start() for x in ths]; [x.join() for x in ths]
def merch_race(i):
    P=f"pm{i}"; cid=8100+i; nm="Racer"+"".join(chr(97+(i*3+k)%26) for k in range(7)).title()
    F.put(f"pay/{P}.json",{"id":P,"status":"review","kind":"merch","name":nm,"pack":"B","cid":cid,"egp":1500})
    race(lambda: CU.owner_decide(OWN,"ok",P))
    rec=F.get(f"pay/{P}.json"); accts=[a for a in F.listdir("accounts") if a.get("name")==nm]
    led=[a for a in accts if C.balance(a["no"])>0]
    return (rec["status"]=="approved" and len(accts)==1 and C.balance(accts[0]["no"])==1000) or ("merch race",rec["status"],len(accts))
t("6 simultaneous owner approvals of a merchant signup: ONE account, approved, credited once", merch_race)
def rech_race(i):
    a=f"rc{i}"; P=f"pr{i}"; cid=8200+i
    F.put(f"pay/{P}.json",{"id":P,"status":"review","kind":"recharge","acct":a,"pack":"B","cid":cid,"egp":1500})
    race(lambda: CU.owner_decide(OWN,"ok",P))
    return (C.balance(a)==1000 and F.get(f"pay/{P}.json")["status"]=="approved") or ("recharge",C.balance(a))
t("6 simultaneous approvals of a recharge: credited once", rech_race)
def mixed(i):
    a=f"mx{i}"; P=f"px{i}"; cid=8300+i
    F.put(f"pay/{P}.json",{"id":P,"status":"review","kind":"recharge","acct":a,"pack":"B","cid":cid,"egp":1500})
    ths=[threading.Thread(target=lambda: CU.owner_decide(OWN,"ok",P)),threading.Thread(target=lambda: CU.owner_decide(OWN,"no",P)),threading.Thread(target=lambda: CU.owner_decide(OWN,"ok",P))]
    [x.start() for x in ths]; [x.join() for x in ths]
    st=F.get(f"pay/{P}.json")["status"]; b=C.balance(a)
    return (st=="approved" and b==1000) or (st=="rejected" and b==0) or ("approve/reject mix inconsistent",st,b)
t("approve and reject at the same moment end consistent (credited iff approved)", mixed)
def not_owner(i):
    a=f"no{i}"; P=f"pn{i}"
    F.put(f"pay/{P}.json",{"id":P,"status":"review","kind":"recharge","acct":a,"pack":"B","cid":8400+i,"egp":1500})
    CU.owner_decide(8400+i,"ok",P)
    return C.balance(a)==0 or "non-owner approved a payment"
t("a normal user cannot approve a payment", not_owner)
print(f"TOTAL {RES['ok']}/{RES['n']}", "ALL PASS" if RES["ok"]==RES["n"] else "FAILURES")
