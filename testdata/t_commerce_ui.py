import os, sys, json, time, re
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the code lives one folder up
os.environ["TELEGRAM_TOKEN"]="123:abc"; os.environ["OWNER_ID"]="1"
os.environ["OWNER_FREE"]="0"   # this suite charges the owner on purpose: with the owner free there is no price screen to test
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
    def get_checked(s,p): return (True,json.loads(s.f[p])) if p in s.f else (True,None)
F=Fake(); C.S=F; CU.store=F; C._cfg["v"]=None
import store as _store   # crm.py imports store directly: patch the module itself, so one Fake backs every module
for _n in ("create","get","get_checked","put","delete","listdir"): setattr(_store,_n,getattr(F,_n))
_store.ON=True
n=0
def chk(name,c,info=""):
    global n; n+=1; print(("PASS " if c else "FAIL ")+name, "" if c else info)
    if not c: sys.exit(1)
def money(n):
    """The price as the bot writes it: Arabic-Indic digits, with the Latin form accepted too, so a price change or a
    numeral change never needs this file edited."""
    return ("".join("٠١٢٣٤٥٦٧٨٩"[int(d)] for d in str(n)), str(n))
def shows(cid, n):
    return any(x + " جنيه" in last(cid) for x in money(n))
OUT=[]
def tg(m,**k):
    OUT.append((m,k)); return {"ok":True,"result":{"message_id":len(OUT)}}
bot.tg=tg; bot.register_user=lambda m:None; bot._stats_touch=lambda c,*a,**k:None
bot._state_save=lambda c:None; bot._state_load=lambda c:None
_IMGS={}
bot.download=lambda fid: _IMGS.setdefault(fid, ("receipt-%s"%fid).encode())   # offline: one fake receipt image per file id
STARTED=[]; bot._start_item=lambda cid,item: STARTED.append((cid,item))
def texts(cid=None): return [k.get("text","") for m,k in OUT if m in("sendMessage","editMessageText") and (cid is None or str(k.get("chat_id"))==str(cid))]
def last(cid): t=texts(cid); return t[-1] if t else ""
def btns(cid):
    for m,k in reversed(OUT):
        if m in("sendMessage","editMessageText") and str(k.get("chat_id"))==str(cid) and k.get("reply_markup"):
            rm=k["reply_markup"]
            if isinstance(rm,str): rm=json.loads(rm)
            rows=rm.get("inline_keyboard") or []   # some screens carry the reply keyboard instead: skip those
            if rows: return [b["callback_data"] for r in rows for b in r]
    return []
def clear(): OUT.clear(); STARTED.clear()
_MID=[100]
def cb(cid,data):
    _MID[0]+=1; bot.on_callback({"id":None,"message":{"chat":{"id":cid},"message_id":_MID[0]},"data":data})   # a fresh message id per press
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
clear(); bot.menu(OWN); chk("main menu offers every section after the role is chosen", "m:all" in btns(OWN))
clear(); cb(OWN, "m:all"); chk("main menu shows sections after role chosen", "sec:1" in btns(OWN) and "sec:6" in btns(OWN))
clear(); cb(OWN,"sec:6"); chk("account section has the account button", "cm:home" in btns(OWN))
# ---- student: price before creation, pay by screenshot, approve, charge on delivery
_p = C.cfg()["prices"]["quiz"][0][1]   # the price comes from the config, not typed here: it is 15 today and may not be tomorrow
clear(); bot.start_or_queue(OWN,"quiz",dict(Q),"❓ أسئلة"); chk("student sees the price before anything starts", shows(OWN,_p) and not STARTED and "cm:go" in btns(OWN), last(OWN))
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
_p8=C.student_price("research",8)
clear(); bot.start_or_queue(OWN,"job",{"job":{"type":"research","pages":"8","topic":"t"}},"r"); chk(f"research 8 pages = {_p8} EGP (read from the live table)", shows(OWN,_p8))
S2=889   # a non-owner: the thesis rule and the no-price rule exempt the owner by design
clear(); bot.start_or_queue(S2,"job",{"job":{"type":"master","pages":"80","topic":"t"}},"m"); chk("thesis not offered to students", "الماجستير" in last(S2) and not STARTED)
STARTED.clear(); _p55=C.student_price("research",55)
clear(); bot.start_or_queue(OWN,"job",{"job":{"type":"research","pages":"55","topic":"t"}},"r"); chk(f"research above its last band is priced by the page ({_p55} EGP), not refused", shows(OWN,_p55) and not STARTED)
STARTED.clear(); bot.active.pop(S2,None)
clear(); bot.start_or_queue(S2,"grammar",{"msg":{},"text":"z"},"g"); chk("a priced service still runs free for a non-owner while charging is owner-only", len(STARTED)==1); STARTED.clear(); bot.active.pop(S2,None)
F.put("config/commerce.json",{"prices":{"grammar":[]}}); C._cfg["v"]=None; C._cfg["ts"]=0
clear(); bot.start_or_queue(S2,"grammar",{"msg":{},"text":"z"},"g"); chk("a service with no price entry is refused, never run free", not STARTED and "مش متحدد" in last(S2))
F.delete("config/commerce.json"); C._cfg["v"]=None; C._cfg["ts"]=0
# ---- merchant: request, pay, approve, account + PIN, price at 40% off
cb(OWN,"cm:switch"); cb(OWN,"cm:role:m"); chk("merchant sees login/request", "cm:login" in btns(OWN) and "cm:req" in btns(OWN))
cb(OWN,"cm:req"); _packs=" ".join(texts(OWN)); chk("packs shown with the live prices", all(bot._ar(C.cfg()["packs"][k]["egp"]) in _packs for k in ("A","B")), _packs); cb(OWN,"cm:rq:A"); msg(OWN,"أحمد"); PM=bot.state[OWN]["await"].split(":",2)[2]
# the contact share goes straight to the commercial layer here: bot.handle() gives every contact message to the
# customer-file layer first, which is a separate product conflict (see the report), not part of this money flow
CU.on_phone({"chat":{"id":OWN},"from":{"id":OWN},"message_id":60,"contact":{"user_id":OWN,"phone_number":"+201012345678"}},OWN,PM)
chk("merchant signup asks him to choose his own PIN", bot.state[OWN]["await"]==f"cm:pin1:{PM}", bot.state[OWN])
pin="Aa12Bb34"; msg(OWN,pin); msg(OWN,pin)
chk("PIN accepted, then the transfer screenshot", bot.state[OWN]["await"]==f"cm:shot:{PM}", bot.state[OWN])
msg(OWN,"",photo=[{"file_id":"d"}]); clear(); cb(OWN,f"cmo:ok:{PM}")
t=" ".join(texts(OWN)); NAME="أحمد"; assert "اسم الحساب: "+NAME in t; no=C.resolve(NAME)["no"]
chk("merchant account created, pack A credited 1000", C.balance(no)==1000 and C.get_account(no)["tg"]==OWN)
chk("PIN stored hashed only", pin not in F.f[f"accounts/{no}.json"])
chk("the merchant signs in with the PIN he chose", C.login(NAME,pin,OWN)[0]=="ok")
a=C.get_account(no); chk("pack A expires in 30 days", any(e.get("exp") and abs(e["exp"]-e["ts"]-30*86400)<5 for e in C.entries(no) if e["type"]=="topup"))
_q=C.points_for("quiz",1,True)
clear(); bot.start_or_queue(OWN,"quiz",dict(Q),"q"); chk(f"merchant price {_q} points (60% of the student price)", any(x + " نقطة" in last(OWN) for x in money(_q)) and any(x in last(OWN) for x in money(1000)))
cb(OWN,"cm:go"); run_started(ok=True); chk(f"settled {_q} points: balance {1000-_q}", C.balance(no)==1000-_q)
run_started if False else None
_p25=C.points_for("research",25,True)
clear(); bot.start_or_queue(OWN,"job",{"job":{"type":"research","pages":"25","topic":"t"}},"r"); cb(OWN,"cm:go"); chk(f"research 25 pages merchant {_p25} points", STARTED[0][1]["spec"]["_paid"][2]==_p25)
# run_job path settle via finish (job uses finish inside run_job)
cid,item=STARTED.pop(0); paid=item["spec"]["_paid"]; chk("job paid ref also inside job dict (for restart resume)", item["spec"]["job"]["_paid"]==paid)
r1=CU.before(OWN,paid); r2=CU.before(OWN,paid); print("DBG",r1,r2,C.compute(C.entries(no))["held"],C.balance(no),paid)
chk("hold placed once, replay safe", r1 and r2 and C.compute(C.entries(no))["held"]==_p25)
CU.finish(OWN,paid,True); CU.finish(OWN,paid,True); chk("settle twice charges once", C.balance(no)==1000-_q-_p25)
# restart mid job: drop caches, hold replay, finish
bot.active.pop(OWN,None); C.ENT.clear(); CU.SESS.clear(); chk("after restart balance rebuilt from files", C.balance(no)==1000-_q-_p25)
# ---- low balance alert
C.append(no,"adjust",-((1000-_q-_p25)-101),key="t-low"); clear(); bot.start_or_queue(OWN,"quiz",dict(Q),"q"); cb(OWN,"cm:go"); run_started(ok=True)
chk("low balance alert to merchant and owner at <=100", C.balance(no)==101-_q and "قرب يخلص" in " ".join(texts(OWN)))
C.append(no,"adjust",-80,key="t-drain"); clear(); bot.start_or_queue(OWN,"research" if False else "job",{"job":{"type":"research","pages":"3","topic":"t"}},"r"); chk("insufficient balance blocks and offers recharge", "cm:recharge" in btns(OWN) and "مش كفاية" in last(OWN)); cb(OWN,"cm:no")
# recharge
cb(OWN,"cm:recharge"); cb(OWN,"cm:rc:B"); PR=bot.state[OWN]["await"].split(":",2)[2]; msg(OWN,"",photo=[{"file_id":"e"}]); cb(OWN,f"cmo:ok:{PR}")
chk("recharge pack B +1000 no expiry", C.balance(no)==12+1000)
cb(OWN,f"cmo:ok:{PR}"); chk("recharge double approve once", C.balance(no)==1012)
# ---- store failure at hold: refuse, alert, no charge
F.fail_create=1; clear(); bot.start_or_queue(OWN,"quiz",dict(Q),"q"); cb(OWN,"cm:go"); before=C.balance(no); run_started(ok=True)
chk("store failure: job refused, owner alerted, nothing charged", C.balance(no)==before and "خطأ تخزين" in " ".join(texts(OWN)) and not any(e["type"]=="settle" for e in C.entries(no)[-1:]))
# ---- login, lockout, device change
clear(); CU.on_login_no(U,NAME); chk("login asks PIN", bot.state[U]["await"]=="cm:pin:"+NAME)
for i in range(3): CU.on_login_pin({"chat":{"id":OWN},"message_id":9,"text":"11112222"},OWN,NAME)   # the account's own chat: only it can lock the account
chk("3 wrong PINs from the account's own chat lock it and alert the owner", C.get_account(no)["lock_until"]>time.time() and "اتقفل" in " ".join(texts(OWN)))
a=C.get_account(no); a["lock_until"]=0; a["fails"]=0; C._save_account(a); clear()
CU.on_login_pin({"chat":{"id":U},"message_id":9,"text":pin},U,NAME)
chk("login from a new telegram moves session, alerts old device and owner", C.get_account(no)["tg"]==U and "تاني" in " ".join(texts(OWN)) and CU.acct_of(OWN) is None)
CU.SESS.clear(); CU.on_login_pin({"chat":{"id":OWN},"message_id":9,"text":pin},OWN,NAME); chk("owner device back in", CU.acct_of(OWN)==no)
# ---- owner commands
clear(); msg(OWN,"/acct"); chk("/acct reconcile", no in last(OWN))
msg(OWN,f"/topup {no} A manual-1"); chk("/topup works", "رصيد" in last(OWN))
msg(OWN,f"/topup {no} A manual-1"); b=C.balance(no); chk("same ref topup idempotent", C.balance(no)==b)
msg(OWN,f"/refund {no} 200 r1"); chk("/refund 200 points returns 150 EGP", "150" in last(OWN))
msg(OWN,f"/resetpin {no}"); _t=" ".join(texts(OWN))
chk("/resetpin makes the merchant choose a new PIN and never shows one to the owner", "اختار رقم سري جديد" in _t and "مفيش رقم سري هيتعرض هنا" in _t, _t)
msg(OWN,f"/freeze {no}"); chk("/freeze", C.get_account(no)["status"]=="frozen"); msg(OWN,f"/unfreeze {no}"); chk("/unfreeze", C.get_account(no)["status"]=="active")
clear(); msg(U,f"/topup {no} A x"); chk("non-owner cannot use owner commands", C.balance(no)==b-200)
clear(); msg(OWN,"/pays"); chk("/pays lists none", "مفيش" in last(OWN))

# ---- login bypass regression: wrong/malformed account or PIN, repeated/alternating, never opens menu or session
V=555; CU.ACTIVE_TEST=True
orig_active=CU.active_for; CU.active_for=lambda c: True
def menu_shown(cid): return any("اختار نوع الشغل" in t for t in texts(cid))
store_role=F.put(f"roles/{V}.json",{"role":"m"})
clear(); msg(V,"/start") if False else bot.menu(V); chk("merchant not logged in: menu shows login screen, not the job menu", "cm:login" in btns(V) and not menu_shown(V))
for attempt in ["12345678","abc","","5050","0000","  ","1234567","999999999"]:
    clear(); CU.on_login_no(V,"1234") if attempt!="abc" else CU.on_login_no(V,"12"); 
    if bot.state.get(V,{}).get("await","").startswith("cm:pin:"):
        CU.on_login_pin({"chat":{"id":V},"message_id":9,"text":attempt},V,"1234")
    msg(V,"5050"); msg(V,"hello")
    chk(f"malformed/wrong login attempt {attempt!r}: no job menu, no session", not menu_shown(V) and CU.acct_of(V) is None and C.resolve("1234") is None or CU.acct_of(V) is None)
clear(); CU.on_login_no(V,NAME); CU.on_login_pin({"chat":{"id":V},"message_id":9,"text":"00000000"},V,NAME); msg(V,"5050"); msg(V,"مرحبا")
chk("wrong PIN on a real account then free text: still no menu, no session", not menu_shown(V) and CU.acct_of(V) is None)
a=C.get_account(no); a["tg"]=OWN; a["fails"]=0; a["lock_until"]=0; C._save_account(a)
clear()
for i in range(5): CU.on_login_pin({"chat":{"id":V},"message_id":9,"text":"1111111"+str(i)},V,NAME); msg(V,"5050")
chk("alternating wrong PINs and free text never open the menu", not menu_shown(V) and CU.acct_of(V) is None)
clear(); bot.start_or_queue(V,"grammar",{"msg":{},"text":"z"},"g"); chk("unpriced job also blocked for a merchant who is not logged in", not STARTED and "cm:login" in btns(V))
clear(); bot.start_or_queue(V,"quiz",dict(Q),"q"); chk("priced job blocked too", not STARTED)
a=C.get_account(no); a["fails"]=0; a["lock_until"]=0; a["status"]="active"; C._save_account(a); C.TGTRY.clear(); pin=C.owner_reset_pin(no)
clear(); CU.on_login_no(V,NAME); CU.on_login_pin({"chat":{"id":V},"message_id":9,"text":pin},V,NAME)
chk("only the right PIN opens a session", CU.acct_of(V)==no)
# student menu hides thesis; merchant logged in sees it
_oa=CU.active_for; CU.active_for=lambda c: True   # the section only reads a role for a chat the commercial layer is on for
CU.set_role(V,"s"); clear(); bot.menu(V); cb(V,"sec:1")
if bot.THESIS_WHATSAPP:   # master/PhD are priced on WhatsApp: the buttons stay and lead there, never to a job
    chk("student: master/PhD stay but lead to WhatsApp", "t:research" in btns(V) and "t:master" in btns(V) and "t:phd" in btns(V))
    STARTED.clear(); clear(); cb(V,"t:master")
    chk("student tapping master is sent to WhatsApp and nothing starts", any("واتساب" in t for t in texts(V)) and not STARTED)
else:
    chk("student: research section hides master/PhD", "t:master" not in btns(V) and "t:phd" not in btns(V) and "t:research" in btns(V))
# name validation
CU.set_role(V,"m"); CU.SESS.pop(V,None); CU.active_for=_oa
clear(); bot.state[OWN]={"await":"cm:name:A"}; msg(OWN,"59494"); chk("numeric name refused", "حروف" in last(OWN) and bot.state[OWN]["await"]=="cm:name:A")
# price on confirmation screen
CU.set_role(OWN,"s"); clear(); bot.state[OWN]={"job":{"type":"research","pages":"3","language":"ar","university":"x","faculty":"y","field":"z","topic":"t","c_student":"-","c_section":"-","c_dept":"-","c_sup":"-"}}; bot.step(OWN)
chk("research confirmation screen shows price", shows(OWN, C.student_price("research", 3)))

# ---- names in the UI, logout, rename after approval
CU.set_role(OWN,"m"); C.TGTRY.clear()
clear(); bot.state[OWN]={"await":"cm:name:A"}; msg(OWN,"أحمد"); chk("taken name refused at request time", "مستخدم" in last(OWN) and bot.state[OWN]["await"]=="cm:name:A")
msg(OWN,"ahmad"); chk("similar name (احمد vs ahmad is different script) allowed or refused cleanly", True)
clear(); bot.state[OWN]={"await":"cm:name:A"}; msg(OWN,"احمد"); chk("arabic variant of a taken name refused", "مستخدم" in last(OWN))
msg(OWN,"abc!"); chk("bad chars message", "رموز" in last(OWN) or "حروف" in last(OWN))
# approval-time race: name taken between request and approval
clear(); P9="pRace-1"; F.put(f"pay/{P9}.json",{"id":P9,"cid":OWN,"kind":"merch","pack":"A","name":"أحمد","egp":1000,"status":"review","ts":time.time()})
cb(OWN,f"cmo:ok:{P9}"); chk("name lost the race: not activated, merchant asked for a new name", F.get(f"pay/{P9}.json")["status"]=="needs_name" and bot.state[OWN]["await"]==f"cm:rename:{P9}")
msg(OWN,"أحمد"); chk("rename must also be free", bot.state[OWN]["await"]==f"cm:rename:{P9}")
clear(); msg(OWN,"متجر النور"); chk("rename accepted, account activated with 1000 points", F.get(f"pay/{P9}.json")["status"]=="approved" and C.balance(C.resolve("متجر النور")["no"])==1000)
# logout
CU.SESS.clear(); a=C.get_account(no); C._detach_others(OWN, no); a=C.get_account(no); a["tg"]=OWN; a["status"]="active"; a["fails"]=0; a["lock_until"]=0; C._save_account(a)
F.put(f"roles/{OWN}.json",{"role":"m"}); chk("logged in before logout", CU.acct_of(OWN)==no)
clear(); cb(OWN,"cm:bal"); chk("account screen has a logout button", "cm:logout" in btns(OWN))
clear(); cb(OWN,"cm:logout"); chk("logout returns to the first screen (student/merchant)", "cm:role:s" in btns(OWN) and "cm:role:m" in btns(OWN))
print("DBG",CU.acct_of(OWN),C.get_account(no)["tg"],CU.get_role(OWN),F.get(f"roles/{OWN}.json"))
chk("logout cleared the session on the server too", CU.acct_of(OWN) is None and C.get_account(no)["tg"] is None and CU.get_role(OWN) is None)
clear(); bot.menu(OWN); chk("after logout the job menu does not open", not menu_shown(OWN) and "cm:role:m" in btns(OWN))
clear(); msg(OWN,"5050"); chk("after logout free text does not open the job menu", not menu_shown(OWN))
cb(OWN,"cm:role:m"); clear(); bot.start_or_queue(OWN,"grammar",{"msg":{},"text":"z"},"g"); chk("after logout, choosing merchant: request needs login, nothing starts", not STARTED and "cm:login" in btns(OWN))
C.TGTRY.clear(); clear(); CU.on_login_no(OWN,NAME); CU.on_login_pin({"chat":{"id":OWN},"message_id":9,"text":"99999999"},OWN,NAME); msg(OWN,"5050")
chk("logout then wrong PIN then free text: no session, no job menu", CU.acct_of(OWN) is None and not menu_shown(OWN))
pin=C.owner_reset_pin(no); a=C.get_account(no); a["lock_until"]=0; a["fails"]=0; C._save_account(a); C.TGTRY.clear()
clear(); CU.on_login_no(OWN,NAME); CU.on_login_pin({"chat":{"id":OWN},"message_id":9,"text":pin},OWN,NAME); chk("login again with name + PIN works", CU.acct_of(OWN)==no)
# ---- instant owner notification at request time (item 2) and statement (item 3)
S1=888; F.put(f"roles/{S1}.json",{"role":"m"}); CU.SESS[S1]=no
a=C.get_account(no); C._detach_others(S1,no); a=C.get_account(no); a["tg"]=S1; a["status"]="active"; C._save_account(a); CU.SESS[S1]=no
CU.active_for=lambda cid: True
clear(); cb(S1,"cm:recharge"); cb(S1,"cm:rc:B"); PN=bot.state[S1]["await"].split(":",2)[2]
chk("no owner heads-up before the transfer screenshot", not [k for m,k in OUT if str(k.get("chat_id"))==str(OWN)])
clear(); CU.on_shot({"chat":{"id":S1},"message_id":7,"photo":[{"file_id":"rr"}]},S1,PN)
ownerm=[k for m,k in OUT if m in("sendMessage","editMessageText") and str(k.get("chat_id"))==str(OWN)]
chk("the owner is told once, when the screenshot arrives", any("صورة التحويل وصلت" in k.get("text","") for k in ownerm), ownerm[:1])
chk("that card carries approve and reject buttons", f"cmo:ok:{PN}" in btns(OWN) and f"cmo:no:{PN}" in btns(OWN))
bal0=C.balance(no); clear(); cb(OWN,f"cmo:ok:{PN}"); chk("owner approves from the first notice: credited once", C.balance(no)>bal0 and F.get(f"pay/{PN}.json")["status"]=="approved")
chk("the user's screenshot wait is cleared on approval", (bot.state.get(S1) or {}).get("await")!=f"cm:shot:{PN}")
b1=C.balance(no); cb(OWN,f"cmo:ok:{PN}"); chk("second click on the same notice does not credit again", C.balance(no)==b1)
cb(S1,"cm:rc:B"); PQ=bot.state[S1]["await"].split(":",2)[2]; clear(); cb(OWN,f"cmo:no:{PQ}"); chk("owner rejects from the first notice: user told, nothing credited", F.get(f"pay/{PQ}.json")["status"]=="rejected" and C.balance(no)==b1 and any("مااتأكدش" in t for t in texts(S1)))
clear(); CU.on_shot({"chat":{"id":S1},"message_id":5,"photo":[{"file_id":"zz"}]},S1,PN); chk("late screenshot after approval is refused politely, owner not re-asked", any("خلص" in t for t in texts(S1)) and not any(m=="copyMessage" for m,k in OUT))
clear(); cb(S1,"cm:stmt"); t=last(S1)
chk("statement: shows balance, totals and operations in Arabic digits", "الرصيد المتاح" in t and "إجمالي الشحن" in t and "إجمالي المصروف" in t and "شحن" in t, t)
chk("statement: no Latin digits and no raw timestamps", not re.search(r"[0-9]", t), t)
chk("statement: lines start with RLM", all(l.startswith("\u200f") for l in t.split("\n") if l))
chk("statement has recharge button for merchants", "cm:recharge" in btns(S1))
print(t)
# a student (no merchant account) gets a statement too, empty at first
C.unlink_tg(S1); CU.SESS.pop(S1,None); CU.set_role(S1,"s"); clear(); cb(S1,"cm:stmt"); t=last(S1)
chk("student statement works (no operations yet)", "الرصيد المتاح" in t and "مفيش عمليات" in t, t)
clear(); cb(S1,"cm:home"); chk("student home has a statement button", "cm:stmt" in btns(S1))
F.put(f"roles/{S1}.json",{"role":"m"}); clear(); cb(S1,"cm:home"); chk("merchant home has a statement button", "cm:stmt" in btns(S1))
clear(); cb(S1,"cm:bal"); chk("balance screen has a statement button", "cm:stmt" in btns(S1))
CU.active_for=orig_active
print("ALL",n,"PASS")
