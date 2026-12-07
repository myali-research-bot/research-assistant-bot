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

import random, traceback, io, contextlib
bot.OWNER=OWN=1; random.seed(7)
CU.set_role(901,"s"); CU.set_role(902,"m"); bot.pipeline.classify=lambda *a,**k:{}
before={k:v for k,v in F.f.items() if k.startswith(("ledger/","accounts/","pay/","config/"))}
raised=[]
def go(label,fn):
    buf=io.StringIO()
    try:
        with contextlib.redirect_stderr(buf): fn()
    except BaseException as e: raised.append((label,repr(e)[:80]))
    if "Traceback" in buf.getvalue(): raised.append((label,"logged traceback: "+buf.getvalue().strip().splitlines()[-1][:80]))
prefixes=["cm:","pay:","qcx:","hs:","ts:","sum:","menu","role","pk:","okp:","no:","x","","cm:ok:","cm:no:","cm:role:","cm:shot:","cm:bal","stat:","bk:"]
junk=["","0","-1","999999999999999999999","../../etc/passwd","'; DROP TABLE","\x00\x01","ا"*3000,"{}","None","pX","1;2;3","%s%s%n"]
N=0
for u in (901,902,555):
    for p in prefixes:
        for j in junk:
            N+=1; go(f"cb {u} {p}{j[:12]}",lambda: cb(u,p+j))
for u in (901,902,555):
    for txt in ["x"*1_500_000,"\u202e"*5000,"/"+"a"*100000,"/acct "+"9"*5000,"\n"*100000,"💥"*50000,"/start "+"z"*70000]:
        N+=1; go(f"msg {u} len{len(txt)}",lambda: msg(u,txt))
after={k:v for k,v in F.f.items() if k.startswith(("ledger/","accounts/","pay/","config/"))}
changed=[k for k in set(before)|set(after) if before.get(k)!=after.get(k)]
print(f"{N} hostile inputs; exceptions/tracebacks: {len(raised)}; money/account/config files changed: {len(changed)}")
for r in raised[:6]: print("RAISED",r)
for c in changed[:6]: print("CHANGED",c)
print("TOTAL", "ALL PASS" if not raised and not changed else "FAILURES")
