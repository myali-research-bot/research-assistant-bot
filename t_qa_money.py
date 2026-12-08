"""QA: ledger and pricing under repetition, replay, races and odd values. Each check runs 10 times on fresh accounts; the line shows pass/total."""
import os, sys, json, time, math, threading
os.environ["TELEGRAM_TOKEN"]="123:abc"; os.environ["OWNER_ID"]="1"
sys.path.insert(0, (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))) == 'testdata' else os.path.dirname(os.path.abspath(__file__))))
import commerce as C
class Fake:
    ON=True
    def __init__(s): s.f={}
    def create(s,p,d):
        if p in s.f: return "exists"
        s.f[p]=json.dumps(d); return True
    def get(s,p,default=None): return json.loads(s.f[p]) if p in s.f else default
    def put(s,p,d): s.f[p]=json.dumps(d); return True
    def delete(s,p): s.f.pop(p,None); return True
    def listdir(s,prefix): return [json.loads(v) for k,v in sorted(s.f.items()) if k.startswith(prefix+"/")]
F=Fake(); C.S=F; C._cfg["v"]=None
def raises(f, exc=Exception):
    try: f()
    except exc: return True
    return False
FAILS=[]; TOTAL=[0,0]
def t(name, f, times=10):
    ok=0; bad=[]
    for i in range(times):
        try: r=f(i)
        except Exception as e: r="EXC "+repr(e)[:70]
        if r is True: ok+=1
        else: bad.append(r)
    TOTAL[0]+=ok; TOTAL[1]+=times
    print(("PASS " if ok==times else "FAIL ")+f"{name}: {ok}/{times}", bad[:1] if bad else "")
    if ok!=times: FAILS.append(name)
U=lambda p,i: f"{p}{i}"
# ---- top-up
def tu1(i):
    a=U("tu",i); C.topup(a,"B","R1")
    for _ in range(9): C.topup(a,"B","R1")
    return C.balance(a)==1000 and len(C.entries(a))==1
t("top-up replayed 10 times credits once", tu1)
t("unknown pack refused", lambda i: raises(lambda: C.topup(U("tp",i),"Z","R"), C.Refused) and C.balance(U("tp",i))==0)
t("pack A expires, pack B does not", lambda i: (C.topup(U("pk",i),"A","a",now=1000), C.balance(U("pk",i),now=1000+31*86400)==0 and (C.topup(U("pk",i),"B","b",now=1000), C.balance(U("pk",i),now=1000+400*86400)==1000)[1])[1])
# ---- hold / settle / release lifecycle
def life(i):
    a=U("lf",i); C.topup(a,"B","t"); C.hold(a,"j1",30)
    c=C.compute(C.entries(a)); ok1= c["available"]==970 and c["held"]==30
    C.settle(a,"j1"); c=C.compute(C.entries(a)); ok2= c["available"]==970 and c["held"]==0
    return ok1 and ok2
t("hold then settle: charged once, hold cleared", life)
def life2(i):
    a=U("lr",i); C.topup(a,"B","t"); C.hold(a,"j1",30); C.release(a,"j1")
    c=C.compute(C.entries(a)); return c["available"]==1000 and c["held"]==0
t("hold then release: fully refunded", life2)
def rep(i):
    a=U("rp",i); C.topup(a,"B","t")
    for _ in range(10): C.hold(a,"j1",30)
    for _ in range(10): C.settle(a,"j1")
    return C.balance(a)==970 and len(C.entries(a))==3
t("hold and settle replayed 10 times: one charge", rep)
def rel_after_settle(i):
    a=U("ras",i); C.topup(a,"B","t"); C.hold(a,"j1",30); C.settle(a,"j1"); r=C.release(a,"j1"); return r is None and C.balance(a)==970
t("release after settle changes nothing", rel_after_settle)
def settle_after_release(i):
    a=U("sar",i); C.topup(a,"B","t"); C.hold(a,"j1",30); C.release(a,"j1")
    try: C.settle(a,"j1")
    except C.Refused: return C.balance(a)==1000
    return "settle after release was accepted (work delivered free / inconsistent)"
t("settle after release is refused", settle_after_release)
def settle_nohold(i):
    a=U("snh",i); C.topup(a,"B","t")
    try: C.settle(a,"ghost")
    except C.Refused: return len(C.entries(a))==1
    return "settle without a hold was accepted"
t("settle without any hold is refused", settle_nohold)
# ---- odd amounts
def odd(i):
    a=U("od",i); C.topup(a,"B","t"); bad=[]
    for v in (0,-5,-0.0001,float("nan"),float("inf"),10**12,True,"10",None,[5],0.5):
        try: C.hold(a,f"x{repr(v)[:12]}",v)
        except (C.Refused,TypeError,ValueError): continue
        bad.append(repr(v))
    ents=[e for e in C.entries(a) if e["type"]=="hold"]
    return (not bad and not ents and C.balance(a)==1000) or f"accepted {bad} holds={len(ents)}"
t("hold refuses 0, negative, NaN, inf, huge, bool, str, None, list, fractional", odd)
def odd_refund(i):
    a=U("or",i); C.topup(a,"B","t"); bad=[]
    for k,v in enumerate((0,-100,float("nan"),10**9,"5",None,True)):
        try: C.refund(a,v,f"r{k}")
        except (C.Refused,TypeError,ValueError): continue
        bad.append(repr(v))
    return (not bad and C.balance(a)==1000) or f"accepted {bad}"
t("refund refuses 0, negative, NaN, more than balance, str, None, bool", odd_refund)
def refund_ok(i):
    a=U("ro",i); C.topup(a,"B","t"); e=C.refund(a,100,"r1"); e2=C.refund(a,100,"r1")
    return C.balance(a)==900 and e["egp_back"]==50 and e2["id"]==e["id"]
t("refund 100 points: 50 EGP back (fee 50), replay does not refund twice", refund_ok)
# ---- insufficient / exact balance
def exact(i):
    a=U("ex",i); C.topup(a,"B","t"); C.hold(a,"a",1000)
    return raises(lambda: C.hold(a,"b",1), C.Refused) and C.balance(a)==0
t("spending exactly the balance works, one more point is refused", exact)
# ---- races
def race_hold(i):
    a=U("rh",i); C.topup(a,"B","t"); res=[]
    def w(k):
        try: C.hold(a,f"j{k}",300); res.append(1)
        except C.Refused: res.append(0)
    ts=[threading.Thread(target=w,args=(k,)) for k in range(12)]; [x.start() for x in ts]; [x.join() for x in ts]
    c=C.compute(C.entries(a)); return (sum(res)==3 and c["held"]==900 and c["available"]==100) or (sum(res),c["held"],c["available"])
t("12 simultaneous 300-point holds on 1000: exactly 3 succeed", race_hold)
def race_same(i):
    a=U("rs",i); C.topup(a,"B","t"); ts=[threading.Thread(target=lambda: C.hold(a,"same",100)) for _ in range(10)]; [x.start() for x in ts]; [x.join() for x in ts]
    return (C.compute(C.entries(a))["held"]==100) or C.compute(C.entries(a))["held"]
t("10 simultaneous holds with the same job id: held once", race_same)
def race_topup(i):
    a=U("rt",i); ts=[threading.Thread(target=lambda: C.topup(a,"B","SAMEREF")) for _ in range(10)]; [x.start() for x in ts]; [x.join() for x in ts]
    return C.balance(a)==1000 or C.balance(a)
t("10 simultaneous approvals of one transfer: credited once", race_topup)
def race_settle_release(i):
    a=U("rsr",i); C.topup(a,"B","t"); C.hold(a,"j",100)
    ts=[threading.Thread(target=lambda: (lambda: C.settle(a,"j"))() if False else None)]
    def s():
        try: C.settle(a,"j")
        except Exception: pass
    def r():
        try: C.release(a,"j")
        except Exception: pass
    th=[threading.Thread(target=s),threading.Thread(target=r)]; [x.start() for x in th]; [x.join() for x in th]
    c=C.compute(C.entries(a)); return (c["held"]==0 and c["available"] in (900,1000)) or (c["held"],c["available"])
t("settle and release racing: hold always ends cleared", race_settle_release)
# ---- pricing: every expectation is read from the live table, never copied into the test
def want(svc,u):
    """The price the table promises: the band that holds u, or the last band plus the per-page tail, or None."""
    tiers=C.cfg()["prices"][svc]
    for mx,egp in tiers:
        if u<=mx: return egp
    return tiers[-1][1]+C.TAIL_EGP*(u-tiers[-1][0]) if svc in C.TAILED else None
def pricing(i):
    bad=[]; fac=C.cfg()["merchant_factor"]; tiers=C.cfg()["prices"]["research"]
    for idx,(mx,egp) in enumerate(tiers):
        for u in ([mx] + ([tiers[idx-1][0]+1] if idx else [1])):
            if C.student_price("research",u)!=egp: bad.append(("s",u,C.student_price("research",u),egp))
            if C.points_for("research",u,True)!=int(round(egp*fac)): bad.append(("m",u))
    for u in (tiers[-1][0]+1,tiers[-1][0]+50,10**9):
        if C.student_price("research",u)!=want("research",u): bad.append(("tail",u,C.student_price("research",u)))
    return not bad or bad
t("research price table: every tier boundary and the page tail, student and merchant", pricing)
def pricing_odd(i):
    bad=[]; low=C.cfg()["prices"]["research"][0][1]
    for u in (0,-1,float("nan"),None,"5",True):
        try: p=C.student_price("research",u)
        except TypeError: continue
        if p is not None and u in (0,-1,float("nan")) and p<low: bad.append((u,p))
    return not bad or bad
t("price of 0, negative, NaN pages is never below the lowest tier", pricing_odd)
def tiers_flat(i):
    fac=C.cfg()["merchant_factor"]; pr=C.cfg()["prices"]
    for svc in ("cv","pptx","format","cite","quiz"):
        tiers=pr[svc]
        if len(tiers)!=1: return svc+" is no longer flat"
        mx,egp=tiers[0]
        if C.student_price(svc,1)!=egp: return svc
        if C.points_for(svc,1,True)!=int(round(egp*fac)): return svc+"m"
        if svc not in C.TAILED and C.student_price(svc,mx+1) is not None: return svc+" sells above its only band"
    for svc in ("translate","summarize","rewrite"):
        for mx,egp in pr[svc]:
            if C.student_price(svc,mx)!=egp: return svc+str(mx)
        last_mx,last_egp=pr[svc][-1]
        if svc in C.TAILED and C.student_price(svc,last_mx+1)!=last_egp+C.TAIL_EGP: return svc+" tail"
        if svc not in C.TAILED and C.student_price(svc,last_mx+1) is not None: return svc+" above table"
    return True
t("flat and 2-tier services price correctly", tiers_flat)
t("no price for thesis/unknown service", lambda i: C.student_price("master",10) is None and C.student_price("nope",1) is None)
# ---- reconcile agrees with memory
def recon(i):
    n=f"M{i}"; F.put(f"accounts/{n}.json",{"no":n,"name":"x","status":"active"}); C.topup(n,"B","t"); C.hold(n,"j",10); C.settle(n,"j")
    r=[x for x in C.reconcile() if x["no"]==n][0]; return (not r["mismatch"] and r["available"]==990) or r
t("reconcile: files and memory agree", recon)
W=['Kareem','Nadine','Soliman','Farida','Tamer','Yasmin','Hosny','Dalia','Ragab','Mervat']
NAME={}
_orig=C.create_account
def _ca(name,tg_id=None):
    no,pin=_orig(name,tg_id=tg_id); NAME[no]=name; return no,pin
C.create_account=_ca
import random as _r
def NM(i,tag):
    return _r.choice(W)+" "+"".join(_r.choice("abcdefghijklmnop") for _ in range(7)).title()
# ---- login lockout (brute force)
def brute(i):
    no,pin=C.create_account(NM(i,"Brute"),tg_id=None); now=time.time(); tg=90000+i; bad="00000001" if pin!="00000001" else "00000002"
    r=[C.login(NAME[no],bad,tg+k,now=now)[0] for k in range(3)]       # 3 wrong from 3 different chats
    if r!=["bad","bad","bad"]: return r
    l=C.login(NAME[no],pin,tg+50,now=now+1)
    if l[0]!="locked": return ("correct PIN accepted during lockout",l)
    after=C.login(NAME[no],pin,tg+60,now=now+1000)
    return after[0]=="ok" or after
t("3 wrong PINs lock the account; the correct PIN is refused while locked, works after", brute)
def freeze(i):
    no,pin=C.create_account(NM(i,"Freeze"),tg_id=None); now=time.time(); bad="00000001" if pin!="00000001" else "00000002"
    for k in range(12): C.login(NAME[no],bad,80000+i*100+k,now=now+k*4000)
    return C.login(NAME[no],pin,70000+i,now=now+10**6)[0]=="frozen"
t("10 wrong PINs over time freeze the account; even the right PIN is refused", freeze)
def flood(i):
    tg=60000+i; res=[C.login(f"nobody{k}",f"1234567{k%10}",tg)[0] for k in range(12)]
    return ("slow" in res) or res
t("one chat guessing many names/PINs gets throttled ('slow')", flood)
def pinfmt(i):
    no,pin=C.create_account(NM(i,"Fmt"),tg_id=None); now=time.time()
    # a PIN account deliberately accepts one pasted trailing space (commerce.login: "a stray space from a paste still
    # logs in, on THIS branch only"), so the padded case is the one that must work; every other shape must not.
    bad = [C.login(NAME[no],p,50000+i*20+j,now=now+j*100000)[0] for j,p in enumerate(("",None,"1234","123456789",pin[:7],"abcdefgh"))]
    pad = C.login(NAME[no],pin+" ",50000+i*20+9,now=now+9*100000)[0]
    return all(x!="ok" for x in bad) and pad=="ok"
t("empty, None, short, long, truncated and letters never log in, while one pasted trailing space still does", pinfmt)
def names(i):
    nm=NM(i,"Uniq"); a,_=C.create_account(nm,tg_id=None)
    bad=[]
    for n in (nm.lower(),nm.replace(" ","  "),nm.upper()+" ",nm.replace("e","a",1)):
        try: C.create_account(n,tg_id=None); bad.append(n)
        except C.Refused: pass
    return not bad or bad
t("names that differ only by case/spaces/one typo are refused as similar", names)
# ---- restart persistence: wipe every in-memory cache, keep only the store
def _restart():
    C._cfg["v"]=None; C._cfg["ts"]=0; C.TGTRY.clear(); C.ENT.clear()
    for n in ("_CACHE","CACHE","_cache"):
        v=getattr(C,n,None)
        if isinstance(v,dict): v.clear()
def persist(i):
    nm=NM(i,"Per"); no,pin=C.create_account(nm,tg_id=7000+i); C.topup(no,"B","PR%d"%i)
    h=C.hold(no,"job%d"%i,30)
    bad="00000001" if pin!="00000001" else "00000002"
    for k in range(3): C.login(nm,bad,7000+i)   # from the account's own chat: a stranger must not be able to lock a claimed account
    before=(C.balance(no),len(C.entries(no)))
    _restart()
    after=(C.balance(no),len(C.entries(no)))
    if before!=after: return ("ledger changed",before,after)
    if C.login(nm,pin,6000,now=time.time()+1)[0]!="locked": return "lockout lost after restart"
    r=C.login(nm,pin,6001,now=time.time()+100000)
    return r[0]=="ok" or r
t("balance, ledger, PIN lockout survive a restart; right PIN works after the lock", persist)
print(f"TOTAL {TOTAL[0]}/{TOTAL[1]}", "FAILED: "+"; ".join(FAILS) if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
