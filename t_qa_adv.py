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
    def get_checked(s,p): return (True,json.loads(s.f[p])) if p in s.f else (True,None)
F=Fake(); C.S=F; CU.store=F; C._cfg["v"]=None
import store as _store   # crm.py (and every other module) imports store directly: patch the module itself, so one Fake backs them all
for _n in ("create","get","get_checked","put","delete","listdir"): setattr(_store,_n,getattr(F,_n))
_store.ON=True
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
_MID=[1000]
def cb(cid,data):
    _MID[0]+=1; bot.on_callback({"id":None,"message":{"chat":{"id":cid},"message_id":_MID[0]},"data":data})
def msg(cid,text="",**kw):
    m={"chat":{"id":cid},"from":{"id":cid},"message_id":50,"text":text}; m.update(kw); bot.handle(m)

def logout_for_real(cid, pin="Ab12Cd34"):
    """Log a chat out for real. An account opened automatically with no PIN is not allowed to leave (its balance would
    be unreachable), so take the PIN step the bot offers him, then log out again."""
    CU.do_logout(cid)
    if CU.acct_of(cid) is None: return
    cb(cid, "cm:setpin")
    msg(cid, pin); msg(cid, pin)
    CU.do_logout(cid)
def run_started(ok=True, builder=None):
    cid,item=STARTED.pop(0)
    bot.active[cid]={}
    def b(c,spec): CU.OUTCOME[c]=ok
    bot.BUILDERS[item["fn"]]=builder or b
    bot._exec_item(cid,item); bot.active.pop(cid,None)
OWN=1; U=777
bot.pipeline.classify=lambda *a,**k:{}
import random, string, copy
bot.RL_MAX=10**9; bot.OWNER=OWN=1
OWNER_CMDS=["/acct","/topup X B R9","/refund X 5 r1","/freeze X","/unfreeze X","/pays","/newcode EVIL 500","/delcode WELCOME","/codes","/ban 12345","/unban 12345","/banned","/backup","/restore","/stats","/health","/resetpin X","/adjust X 500"]
GUARDED=("ledger/","accounts/","accounts_revoked/","names/","pay/","config/","codes_used/","refs/")
def snap(): return {k:v for k,v in F.f.items() if k.startswith(GUARDED)}
MONEY=("ledger/","pay/","config/","codes_used/","refs/","accounts_revoked/")
def msnap(): return {k:v for k,v in F.f.items() if k.startswith(MONEY)}
F.put("config/codes.json",{"WELCOME":{"value":50,"max":9,"exp":0,"active":True,"ts":1}})
F.put("pay/pX.json",{"id":"pX","status":"review","kind":"recharge","acct":"X","pack":"B","cid":777,"egp":1500})
C.topup("X","B","seed")
RES={"ok":0,"n":0}; FAILS=[]
def chk2(name,c,info=""):
    RES["n"]+=1; RES["ok"]+=bool(c); print(("PASS " if c else "FAIL ")+name,"" if c else info)
    if not c: FAILS.append(name)
MAL=777; MERCH=778; NEWB=779
CU.set_role(MAL,"s"); CU.set_role(MERCH,"m")
before=snap()
# ---- owner commands from a normal user and from a not-logged-in merchant
for who in (MAL,MERCH):
    clear()
    for c in OWNER_CMDS:
        try: msg(who,c,uid=who)
        except Exception as e: chk2(f"owner command {c} from {who} raised",False,repr(e))
    chk2(f"all {len(OWNER_CMDS)} owner commands from chat {who} change no money/account/config/ban data", snap()==before and not bot.is_banned(12345), [k for k in snap() if snap()[k]!=before.get(k)][:3])
    chk2(f"...and none of them sent owner-only output to chat {who}", not any(("رصيد" in t and "نقطة" in t and "X" in t) or "المحظورين" in t for t in texts(who)), texts(who)[:2])
# ---- owner buttons from a normal user
for who in (MAL,MERCH):
    for d in ("cmo:ok:pX","cmo:no:pX","bk:now","bk:m:abc","bk:a:abc","bk:x:abc"):
        try: cb(who,d)
        except Exception as e: chk2(f"owner button {d} raised",False,repr(e))
    chk2(f"owner buttons from chat {who} do nothing (payment still pending, balance unchanged)", F.get("pay/pX.json")["status"]=="review" and C.balance("X")==1000)
# ---- callback tampering fuzz from a normal user, a merchant, a brand-new user
SEEDS=["cm:go","cm:no","cm:role:x","cm:role:s","cm:role:m","cm:pack:Z","cm:pack:A","cm:login","cm:code","cm:invite","cm:stmt","cm:prices","cm:bal","cm:recharge","cm:logout","cm:switch","cm:req","cm:home","cm:shot:../../x","sec:0","sec:99","sec:-1","sec:","tl:xx","tl:<b>","tl:change","hs:","hs:../x","hs:" + "9"*500,"ts:s:nope","ts:q:1","ts:","qcx:nope","qcx:","qlist","rate:9","rate:-1","rate:x","m:menu","m:zzz","o:zzz","t:zzz","t:","rw:zzz","cf:zzz","cvl:zzz","","x","::::",":","a"*3000,"cm:"+"b"*3000,"\u202e\u0000","cmo:","cmo:ok:","cmo:ok:../../ledger/X","bk:","bk::","bk:m:"]
rnd=random.Random(7)
def junk(): return "".join(rnd.choice(string.ascii_letters+":_-/0123456789") for _ in range(rnd.randint(0,40)))
fuzz=SEEDS+[junk() for _ in range(150)]+[k+":"+junk() for k in ("cm","sec","tl","hs","ts","qcx","rate","t","o","m","rw","cf","cvl","bk","cmo") for _ in range(10)]
exc=[]
for who in (MAL,MERCH,NEWB):
    for d in fuzz:
        try: cb(who,d)
        except Exception as e: exc.append((who,d[:30],repr(e)[:60]))
chk2(f"{3*len(fuzz)} tampered callbacks from 3 users: no exception escapes", not exc, exc[:3])
chk2("...and no money, account, payment, config or ban data changed", snap()==before, [k for k in snap() if snap()[k]!=before.get(k)][:3])
exc=[]
for who in (MAL,MERCH,NEWB):
    for d in (None,123,{}):
        try: bot.on_callback({"id":None,"message":{"chat":{"id":who},"message_id":1},"data":d})
        except Exception as e: exc.append((who,repr(d),repr(e)[:50]))
    for q in ({"id":None,"data":"m:menu"},{"id":None,"message":{},"data":"m:menu"},{}):
        try: bot.on_callback(q)
        except Exception as e: exc.append(("shape",repr(q)[:30],type(e).__name__))
chk2("malformed callback objects (no data / no message / empty): handled", not exc, exc[:3])
# ---- giant / hostile messages in every await state
STATES=["cm:no","cm:code","cm:pin:X","cm:shot:pX","other:trans","other:rewrite","other:sum","other:cite","other:grammar","other:quiz","other:pptx","other:cv","report","rate_text","topic","cf"]
exc=[]; mbefore=msnap(); acc_before={k:v for k,v in F.f.items() if k.startswith(("accounts/","names/"))}
big=["A"*200000,"ب"*100000,"\u202e"*5000,"\x00"*100,"💣"*20000,"\n"*50000," ","","DROP TABLE users; --","{{7*7}} ${7*7} %s %d","/"+"a"*5000]
for who in (MAL,MERCH,NEWB):
    for aw in STATES:
        for txt in big:
            bot.state[who]={"await":aw,"job":{}}
            try: msg(who,txt,uid=who)
            except Exception as e: exc.append((aw,repr(txt)[:12],repr(e)[:70]))
        bot.state.pop(who,None)
chk2(f"{3*len(STATES)*len(big)} hostile/giant messages across {len(STATES)} states: no exception escapes", not exc, exc[:3])
chk2("...and still no money/payment/config/ban data changed", msnap()==mbefore, [k for k in msnap() if msnap()[k]!=mbefore.get(k)][:3])
chk2("...and every account that already existed is byte-for-byte unchanged", {k:v for k,v in F.f.items() if k.startswith(("accounts/","names/")) and k in acc_before}==acc_before)
_newacc=[json.loads(v) for k,v in F.f.items() if k.startswith("accounts/") and k not in acc_before]
chk2("...and any account a stray message opened is an automatic student account with zero balance",
     all(a.get("auto") is True and a.get("role")=="s" and C.balance(a["no"])==0 for a in _newacc), _newacc[:2])
# ---- messages with odd shapes
exc=[]
for m in ({"chat":{"id":MAL},"from":{"id":MAL}},{"chat":{"id":MAL},"from":{"id":MAL},"text":None},{"chat":{"id":MAL},"from":{"id":MAL},"document":{}},{"chat":{"id":MAL},"from":{"id":MAL},"photo":[]},{"chat":{"id":MAL},"from":{"id":MAL},"voice":{}},{"chat":{"id":MAL},"from":{"id":MAL},"text":"/start ref_"},{"chat":{"id":MAL},"from":{"id":MAL},"text":"/start ref_99999999999999999999999"},{"chat":{"id":MAL},"from":{"id":MAL},"document":{"file_id":"zz","file_size":10**12}}):
    try: bot.handle(m)
    except Exception as e: exc.append((repr(m)[:60],repr(e)[:60]))
chk2("odd message shapes (no text, empty document, empty photo, bad ref payload, 1 TB file): handled", not exc, exc[:3])
# ---- merchant not logged in cannot reach any paid feature (commerce live for everyone, not only the owner)
F.put('config/commerce.json',{'owner_test_mode':False}); C._cfg['v']=None; C._cfg['ts']=0
clear(); logout_for_real(MERCH)      # the hostile-input block above opened an automatic account for this chat: detach it for real
CU.set_role(MERCH,'m'); bot.active.pop(MERCH,None)
bot.state.pop(MERCH,None); CU.SESS.pop(MERCH,None); clear()
chk2("merchant chat starts this block with no account", CU.acct_of(MERCH) is None and C.account_of_tg(MERCH) is None, CU.acct_of(MERCH))
for fn in ("translate","summarize","rewrite","pptx","quiz","cite","format","cv_build"):
    clear(); bot.start_or_queue(MERCH,fn,{"msg":{},"text":"x"*500},"t")
    chk2(f"merchant without login: {fn} is NOT started", not STARTED and not bot.active.get(MERCH) and ("cm:login" in btns(MERCH) or "cm:req" in btns(MERCH)))
    bot.active.pop(MERCH,None)
clear(); bot.start_or_queue(MERCH,"job",{"job":{"type":"research","pages":5,"topic":"x"}},"r"); chk2("merchant without login: research is NOT started", not STARTED)
before=snap()
# ---- wrong PIN lockout never reaches the menu
a,pin=C.create_account("Hacker Target",tg_id=None)
BAD="99999999" if pin!="99999999" else "11223344"
logout_for_real(NEWB); CU.SESS.pop(NEWB,None)   # NEWB is on an automatic account opened by the hostile-input block: log out first
CU.set_role(NEWB,"m"); clear()
chk2("PIN block starts from a logged-out chat", CU.acct_of(NEWB) is None and C.account_of_tg(NEWB) is None, CU.acct_of(NEWB))
for i in range(12):
    bot.state[NEWB]={"await":"cm:no"}; msg(NEWB,"Hacker Target",uid=NEWB)
    bot.state[NEWB]={"await":"cm:pin:"+a if a else ""}; 
    try: msg(NEWB,BAD,uid=NEWB)
    except Exception as e: chk2("wrong pin raised",False,repr(e)); break
chk2("12 wrong PINs: still not logged in", CU.acct_of(NEWB) is None and C.account_of_tg(NEWB) is None)
chk2("...and the chat was never shown the job menu after a wrong PIN", not any(m=="sendMessage" and "sec:1" in json.dumps(k.get("reply_markup","")) for m,k in OUT if k.get("chat_id")==NEWB))
print(f"TOTAL {RES['ok']}/{RES['n']}", "FAILED: "+"; ".join(FAILS) if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
