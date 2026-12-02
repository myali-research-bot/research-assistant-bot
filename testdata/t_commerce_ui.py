import os, sys, json, time, re
os.environ["TELEGRAM_TOKEN"]="123:abc"; os.environ["OWNER_ID"]="1"
sys.path.insert(0,'/tmp/fix')
import bot, commerce as C, commerce_ui as CU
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
OWN=1; U=777
bot.pipeline.classify=lambda *a,**k:{}
Q={"msg":{}, "text":"x"*100}
# ---- free path for everyone else
clear(); bot.start_or_queue(U,"quiz",dict(Q),"q"); chk("non-owner: request goes straight through (free), no price screen", len(STARTED)==1 and not texts(U)); STARTED.clear(); bot.active.pop(U,None)
# ---- first screen
clear(); bot.menu(OWN); chk("owner first screen asks student/merchant", "cm:role:s" in btns(OWN) and "cm:role:m" in btns(OWN))
cb(OWN,"cm:role:s"); chk("role student saved", CU.get_role(OWN)=="s")
clear(); bot.menu(OWN); chk("main menu shows after role chosen, with account button", "cm:home" in btns(OWN) and "t:research" in btns(OWN))
# ---- student: price before creation, pay by screenshot, approve, charge on delivery
clear(); bot.start_or_queue(OWN,"quiz",dict(Q),"❓ أسئلة"); chk("student sees price 15 EGP before anything starts", "15 جنيه" in last(OWN) and not STARTED and "cm:go" in btns(OWN))
clear(); cb(OWN,"cm:go"); chk("payment numbers shown", "01065504154" in last(OWN) and "01212961683" in last(OWN) and bot.state[OWN]["await"].startswith("cm:shot:"))
P=bot.state[OWN]["await"].split(":",2)[2]
clear(); msg(OWN,"hi"); chk("text instead of picture is refused politely", "صورة" in last(OWN) and F.get(f"pay/{P}.json")["status"]=="await_shot")
clear(); msg(OWN,"",photo=[{"file_id":"a"}]); chk("screenshot forwarded to owner with approve/reject", any(m=="copyMessage" for m,k in OUT) and f"cmo:ok:{P}" in btns(OWN) and f"cmo:no:{P}" in btns(OWN) and F.get(f"pay/{P}.json")["status"]=="review")
chk("nothing started before approval", not STARTED and C.balance(f"s{OWN}")==0)
clear(); cb(OWN,f"cmo:ok:{P}"); chk("approve: credit 15 and job started with paid ref", C.balance(f"s{OWN}")==15 and len(STARTED)==1 and STARTED[0][1]["spec"]["_paid"][0]=="s")
cb(OWN,f"cmo:ok:{P}"); chk("double approve click does not credit twice", C.balance(f"s{OWN}")==15 and len(STARTED)==1)
run_started(ok=True); chk("delivered: held then settled, balance 0", C.balance(f"s{OWN}")==0 and C.compute(C.entries(f"s{OWN}"))["held"]==0 and any(e["type"]=="settle" for e in C.entries(f"s{OWN}")))
# ---- failure refunds to credit, next job uses credit without paying
clear(); bot.start_or_queue(OWN,"quiz",dict(Q),"q2"); cb(OWN,"cm:go"); P2=bot.state[OWN]["await"].split(":",2)[2]; msg(OWN,"",photo=[{"file_id":"b"}]); cb(OWN,f"cmo:ok:{P2}")
run_started(ok=False); chk("failed job: nothing charged, credit kept", C.balance(f"s{OWN}")==15 and any(e["type"]=="release" for e in C.entries(f"s{OWN}")))
clear(); bot.start_or_queue(OWN,"quiz",dict(Q),"q3"); chk("credit offered on next request", "رصيد" in last(OWN)); cb(OWN,"cm:go"); chk("credit used, no payment asked", len(STARTED)==1 and not bot.state.get(OWN,{}).get("await","").startswith("cm:shot"))
def boom(c,s): raise RuntimeError("x")
run_started(builder=boom); chk("builder crash: released, not charged", C.balance(f"s{OWN}")==15)
# reject
clear(); bot.start_or_queue(OWN,"cite",{"msg":{},"text":"y","style":"apa"},"c")
# credit 15 < 25, so pay
cb(OWN,"cm:go"); P3=bot.state[OWN]["await"].split(":",2)[2]; msg(OWN,"",photo=[{"file_id":"c"}]); clear(); cb(OWN,f"cmo:no:{P3}")
chk("reject: student told, no credit, nothing started", "مااتأكدش" in " ".join(texts(OWN)) and not STARTED and C.balance(f"s{OWN}")==15)
# ---- research job path (pages) + thesis blocked for student
clear(); bot.start_or_queue(OWN,"job",{"job":{"type":"research","pages":"8","topic":"t"}},"r"); chk("research 8 pages = 50 EGP", "50 جنيه" in last(OWN))
clear(); bot.start_or_queue(OWN,"job",{"job":{"type":"master","pages":"80","topic":"t"}},"m"); chk("thesis not offered to students", "الماجستير" in last(OWN) and not STARTED)
clear(); bot.start_or_queue(OWN,"job",{"job":{"type":"research","pages":"45","topic":"t"}},"r"); chk("over-size research refused with advice", "قسّم" in last(OWN) and not STARTED)
clear(); bot.start_or_queue(OWN,"grammar",{"msg":{},"text":"z"},"g"); chk("services with no price stay free", len(STARTED)==1); STARTED.clear(); bot.active.pop(OWN,None)
# ---- merchant: request, pay, approve, account + PIN, price at 40% off
cb(OWN,"cm:switch"); cb(OWN,"cm:role:m"); chk("merchant sees login/request", "cm:login" in btns(OWN) and "cm:req" in btns(OWN))
cb(OWN,"cm:req"); chk("packs shown", "1000" in last(OWN) and "1500" in last(OWN)); cb(OWN,"cm:rq:A"); msg(OWN,"أحمد"); PM=bot.state[OWN]["await"].split(":",2)[2]
msg(OWN,"",photo=[{"file_id":"d"}]); clear(); cb(OWN,f"cmo:ok:{PM}")
t=" ".join(texts(OWN)); no=re.search(r"رقم الحساب: (\d{4})",t).group(1); pin=re.search(r"الرقم السري: (\d{8})",t).group(1)
chk("merchant account created, pack A credited 1000", C.balance(no)==1000 and C.get_account(no)["tg"]==OWN)
chk("PIN stored hashed only", pin not in F.f[f"accounts/{no}.json"])
a=C.get_account(no); chk("pack A expires in 30 days", any(e.get("exp") and abs(e["exp"]-e["ts"]-30*86400)<5 for e in C.entries(no) if e["type"]=="topup"))
clear(); bot.start_or_queue(OWN,"quiz",dict(Q),"q"); chk("merchant price 9 points (40% off 15)", "9 نقطة" in last(OWN) and "1000" in last(OWN))
cb(OWN,"cm:go"); run_started(ok=True); chk("settled 9 points: balance 991", C.balance(no)==991)
run_started if False else None
clear(); bot.start_or_queue(OWN,"job",{"job":{"type":"research","pages":"25","topic":"t"}},"r"); cb(OWN,"cm:go"); chk("research 25 pages merchant 72 points", STARTED[0][1]["spec"]["_paid"][2]==72)
# run_job path settle via finish (job uses finish inside run_job)
cid,item=STARTED.pop(0); paid=item["spec"]["_paid"]; chk("job paid ref also inside job dict (for restart resume)", item["spec"]["job"]["_paid"]==paid)
r1=CU.before(OWN,paid); r2=CU.before(OWN,paid); print("DBG",r1,r2,C.compute(C.entries(no))["held"],C.balance(no),paid)
chk("hold placed once, replay safe", r1 and r2 and C.compute(C.entries(no))["held"]==72)
CU.finish(OWN,paid,True); CU.finish(OWN,paid,True); chk("settle twice charges once", C.balance(no)==991-72)
# restart mid job: drop caches, hold replay, finish
bot.active.pop(OWN,None); C.ENT.clear(); CU.SESS.clear(); chk("after restart balance rebuilt from files", C.balance(no)==919)
# ---- low balance alert
C.append(no,"adjust",-(919-101),key="t-low"); clear(); bot.start_or_queue(OWN,"quiz",dict(Q),"q"); cb(OWN,"cm:go"); run_started(ok=True)
chk("low balance alert to merchant and owner at <=100", C.balance(no)==92 and "قرب يخلص" in " ".join(texts(OWN)))
C.append(no,"adjust",-80,key="t-drain"); clear(); bot.start_or_queue(OWN,"research" if False else "job",{"job":{"type":"research","pages":"3","topic":"t"}},"r"); chk("insufficient balance blocks and offers recharge", "cm:recharge" in btns(OWN) and "مش كفاية" in last(OWN)); cb(OWN,"cm:no")
# recharge
cb(OWN,"cm:recharge"); cb(OWN,"cm:rc:B"); PR=bot.state[OWN]["await"].split(":",2)[2]; msg(OWN,"",photo=[{"file_id":"e"}]); cb(OWN,f"cmo:ok:{PR}")
chk("recharge pack B +1000 no expiry", C.balance(no)==12+1000)
cb(OWN,f"cmo:ok:{PR}"); chk("recharge double approve once", C.balance(no)==1012)
# ---- store failure at hold: refuse, alert, no charge
F.fail_create=1; clear(); bot.start_or_queue(OWN,"quiz",dict(Q),"q"); cb(OWN,"cm:go"); before=C.balance(no); run_started(ok=True)
chk("store failure: job refused, owner alerted, nothing charged", C.balance(no)==before and "خطأ تخزين" in " ".join(texts(OWN)) and not any(e["type"]=="settle" for e in C.entries(no)[-1:]))
# ---- login, lockout, device change
clear(); CU.on_login_no(U,"1234"); chk("login asks PIN", bot.state[U]["await"]=="cm:pin:1234")
for i in range(3): msg(U,"00000000") if False else CU.on_login_pin({"chat":{"id":U},"message_id":9,"text":"11112222"},U,no)
chk("3 wrong PINs lock the account and alert owner", C.get_account(no)["lock_until"]>time.time() and "اتقفل" in " ".join(texts(OWN)))
a=C.get_account(no); a["lock_until"]=0; a["fails"]=0; C._save_account(a); clear()
CU.on_login_pin({"chat":{"id":U},"message_id":9,"text":pin},U,no)
chk("login from a new telegram moves session, alerts old device and owner", C.get_account(no)["tg"]==U and "تاني" in " ".join(texts(OWN)) and CU.acct_of(OWN) is None)
CU.SESS.clear(); CU.on_login_pin({"chat":{"id":OWN},"message_id":9,"text":pin},OWN,no); chk("owner device back in", CU.acct_of(OWN)==no)
# ---- owner commands
clear(); msg(OWN,"/acct"); chk("/acct reconcile", no in last(OWN))
msg(OWN,f"/topup {no} A manual-1"); chk("/topup works", "رصيد" in last(OWN))
msg(OWN,f"/topup {no} A manual-1"); b=C.balance(no); chk("same ref topup idempotent", C.balance(no)==b)
msg(OWN,f"/refund {no} 200 r1"); chk("/refund 200 points returns 150 EGP", "150" in last(OWN))
msg(OWN,f"/resetpin {no}"); chk("/resetpin gives new 8-digit pin", re.search(r"\d{8}",last(OWN)) is not None)
msg(OWN,f"/freeze {no}"); chk("/freeze", C.get_account(no)["status"]=="frozen"); msg(OWN,f"/unfreeze {no}"); chk("/unfreeze", C.get_account(no)["status"]=="active")
clear(); msg(U,f"/topup {no} A x"); chk("non-owner cannot use owner commands", C.balance(no)==b-200)
clear(); msg(OWN,"/pays"); chk("/pays lists none", "مفيش" in last(OWN))
print("ALL",n,"PASS")
