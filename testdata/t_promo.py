import os, sys, json, time, re
os.environ["TELEGRAM_TOKEN"]="123:abc"; os.environ["OWNER_ID"]="1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the code lives one folder up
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
    def get_checked(s,p): return (True,json.loads(s.f[p])) if p in s.f else (True,None)   # crm.py reads through it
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
bot.RL_MAX=10**9; import promo
S1=555001; S2=555002; S3=555003
for c in (S1,S2,S3): CU.set_role(c,"s")
def owner(t): msg(OWN,t)
clear(); owner("/newcode WELCOME 50 2 10"); chk("owner creates a code", "WELCOME" in last(OWN) and "50" in last(OWN), last(OWN))
clear(); owner("/newcode welcome 50"); chk("duplicate code refused (case-insensitive)", "موجود" in last(OWN))
clear(); owner("/newcode AB 50"); chk("too short refused", "6" in last(OWN))
clear(); owner("/newcode BIGVAL 5000"); chk("huge value refused", "بين 1 و1000" in last(OWN))
clear(); owner("/newcode NEGVAL -5"); chk("negative value refused", "بين 1 و1000" in last(OWN))
clear(); owner("/newcode X1"); chk("missing value gives usage", "الصيغة" in last(OWN))
clear(); msg(S1,"/newcode HACK 999",uid=S1); chk("normal user cannot create codes", "HACK" not in json.dumps(F.get("config/codes.json",{})))
# redeem
clear(); cb(S1,"cm:code"); chk("code button asks for the code", bot.state[S1]["await"]=="cm:code")
clear(); msg(S1,"welcome"); chk("code redeemed (case-insensitive), balance up by 50", C.balance(f"s{S1}")==50 and "50" in last(S1), (C.balance(f"s{S1}"),last(S1)))
chk("await cleared after success", S1 not in bot.state or bot.state[S1].get("await")!="cm:code")
clear(); bot.state[S1]={"await":"cm:code"}; msg(S1,"WELCOME"); chk("same account cannot use it twice", C.balance(f"s{S1}")==50 and "قبل كده" in last(S1))
cb(S2,"cm:code"); msg(S2,"WELCOME"); chk("second account can (max 2)", C.balance(f"s{S2}")==50)
cb(S3,"cm:code"); clear(); msg(S3,"WELCOME"); chk("third refused: max uses reached, nothing credited, record removed", C.balance(f"s{S3}")==0 and "خلص" in last(S3) and len(F.listdir("codes_used/WELCOME"))==2, last(S3))
cb(S3,"cm:code"); clear(); msg(S3,"NOPE"); a=last(S3)
owner("/delcode WELCOME"); cb(S3,"cm:code"); clear(); msg(S3,"WELCOME"); chk("wrong and disabled codes give the same answer (no hints)", last(S3)==a and C.balance(f"s{S3}")==0, (a,last(S3)))
owner("/newcode OLDCOD 10 5 1"); d=F.get("config/codes.json"); d["OLDCOD"]["exp"]=time.time()-5; F.put("config/codes.json",d)
cb(S3,"cm:code"); clear(); msg(S3,"OLDCOD"); chk("expired code refused", "انتهت" in last(S3) and C.balance(f"s{S3}")==0)
cb(S3,"cm:code"); clear(); msg(S3,"  \u202e!!  "); chk("garbage text: polite refusal", C.balance(f"s{S3}")==0 and last(S3))
# ledger failure leaves nothing behind
owner("/newcode FAILME 20 5 5"); orig=C.append
def boom(*a,**k): raise C.StoreError("x")
C.append=boom; cb(S3,"cm:code"); clear(); msg(S3,"FAILME"); C.append=orig
chk("ledger failure: user told, usage record rolled back", "مفيش حاجة اتسجلت" in last(S3) and F.listdir("codes_used/FAILME")==[])
cb(S3,"cm:code"); msg(S3,"FAILME"); chk("retry after failure works", C.balance(f"s{S3}")==20)
# merchant needs a logged-in account
M=555004; CU.set_role(M,"m"); cb(M,"cm:code"); clear(); msg(M,"FAILME"); chk("merchant not logged in is sent to login, not credited", "cm:login" in btns(M) or "cm:req" in btns(M))
# race: two threads, one account
import threading
owner("/newcode RACE01 30 5 5"); R=555005; CU.set_role(R,"s"); res=[]
ts=[threading.Thread(target=lambda: res.append(promo.redeem(f"s{R}","RACE01")[0])) for _ in range(8)]
[t.start() for t in ts]; [t.join() for t in ts]
chk("8 simultaneous taps: credited exactly once", C.balance(f"s{R}")==30 and sum(res)==1, (C.balance(f"s{R}"),res))
owner("/newcode RACE02 10 3 5"); res=[]; accts=[f"s{600000+i}" for i in range(10)]
ts=[threading.Thread(target=lambda a=a: res.append(promo.redeem(a,"RACE02")[0])) for a in accts]
[t.start() for t in ts]; [t.join() for t in ts]
paid=sum(1 for a in accts if C.balance(a)==10)
chk("10 accounts race for a 3-use code: credited accounts never exceed the max", paid<=3 and paid>=1, paid)
print("race note: credited", paid, "of max 3")
# invites
A=700001; B_=700002
bot.register_user=lambda m:None
F.put("users.json",{str(A):{"name":"A"}}); bot.register_user=lambda m:None
CU.set_role(A,"s")
clear(); msg(B_,"/start ref_%d"%A); chk("new user via link: referrer recorded", F.get(f"refs/{B_}.json",{}).get("ref")==A)
msg(B_,"/start ref_700009"); chk("second link never overwrites the first", F.get(f"refs/{B_}.json",{}).get("ref")==A)
SELF=700003; msg(SELF,"/start ref_%d"%SELF); chk("self-invite ignored", F.get(f"refs/{SELF}.json") is None)
OLDU=700004; F.put("users.json",{str(A):{},str(OLDU):{}}); msg(OLDU,"/start ref_%d"%A); chk("existing user cannot be 'invited'", F.get(f"refs/{OLDU}.json") is None)
msg(700005,"/start ref_abc"); chk("malformed ref ignored", F.get("refs/700005.json") is None)
CU.set_role(B_,"s")
chk("no reward before a payment", C.balance(f"s{A}")==0 and C.balance(f"s{B_}")==0)
clear(); CU.promo_paid(B_); chk("first approved payment pays both (defaults 20 / 10)", C.balance(f"s{A}")==20 and C.balance(f"s{B_}")==10, (C.balance(f"s{A}"),C.balance(f"s{B_}")))
chk("both are told", any("20" in t for t in texts(A)) and any("10" in t for t in texts(B_)))
CU.promo_paid(B_); CU.promo_paid(B_); chk("repeat / replay never pays again", C.balance(f"s{A}")==20 and C.balance(f"s{B_}")==10)
# referrer with no wallet stays pending, no reward lost or paid wrongly
X=700010; Y=700011; F.put("users.json",{str(X):{}}); msg(Y,"/start ref_%d"%X); CU.set_role(Y,"s")
CU.promo_paid(Y); chk("referrer without a role: nothing paid, stays pending", C.balance(f"s{Y}")==0 and F.get(f"refs/{Y}.json")["status"]=="pending")
CU.set_role(X,"s"); CU.promo_paid(Y); chk("paid at the next approved payment once the wallet exists", C.balance(f"s{X}")==20 and C.balance(f"s{Y}")==10)
# invite screen
clear(); bot.BOT_USER="tagropa_2026_bot"; cb(A,"cm:invite"); chk("invite link shown with the user's own id", f"https://t.me/tagropa_2026_bot?start=ref_{A}" in last(A) and "20" in last(A), last(A))
clear(); cb(A,"cm:home"); chk("home has code + invite buttons (student)", "cm:code" in btns(A) and "cm:invite" in btns(A))
chk("list shows usage", "WELCOME" in (lambda: (owner("/codes"), last(OWN))[1])())
# ---- a code typed during the signup phone step is answered honestly instead of being swallowed silently
import store as _store
for _k in ("create","get","get_checked","put","delete","listdir"): setattr(_store,_k,getattr(F,_k))
_store.ON=True
NEW=909001
clear(); msg(NEW,"السلام عليكم"); chk("fresh chat: the CRM asks for the name first", "اسمك" in last(NEW), last(NEW))
clear(); msg(NEW,"محمد علي"); chk("then it asks for the phone", "رقمك" in last(NEW), last(NEW))
clear(); msg(NEW,"WELCOME"); chk("a code typed at the phone step is named, not silently swallowed", "كود خصم" in last(NEW) and "خلّص التسجيل" in last(NEW), last(NEW))
print("ALL PASS",n)
