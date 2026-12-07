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
OWN=1; U=777
bot.pipeline.classify=lambda *a,**k:{}
bot.RL_MAX=10**9
clear(); cb(U,"cm:prices"); chk("non-charged user is told services are free (no misleading prices)", "مجانية" in last(U))
clear(); cb(OWN,"cm:prices"); chk("no role yet: asks student/merchant first", "cm:role:s" in btns(OWN))
cb(OWN,"cm:role:s")
clear(); cb(OWN,"cm:prices"); t=last(OWN)
chk("student sees EGP prices for every service", all(w in t for w in ("بحث","ترجمة","تلخيص","إعادة صياغة","عرض تقديمي","سيرة ذاتية","تنسيق","توثيق","أسئلة")) and "جنيه" in t and "نقطة" not in t, t)
chk("student numbers match the live price table", "٣٠ جنيه" in t and "١٢٠ جنيه" in t and "٦٠ جنيه" in t and "١٥ جنيه" in t and "٢٠ جنيه" in t and "٤٠ جنيه" in t, t)
chk("tiers are readable ranges", "حتى ٥ صفحات" in t and "من ٦ إلى ١٠ صفحات" in t and "من ١١ إلى ٢٠ صفحات" in t and "من ٢١ إلى ٣٠ صفحات" in t, t)
chk("students never see the merchant factor or points", "تاجر" not in t and "0.6" not in t and "٠٫٦" not in t)
chk("master/PhD not listed for students", "ماجستير" not in t and "دكتوراه" not in t)
# price table change is reflected (no hard-coded numbers)
C._cfg["v"]=None; F.put("config/commerce.json",{"prices":{"quiz":[[1,99]]}}); C._cfg["ts"]=0
clear(); cb(OWN,"cm:prices"); chk("a changed price shows immediately in the screen", "٩٩ جنيه" in last(OWN))
F.put("config/commerce.json",{}); C._cfg["v"]=None
# merchant sees points
CU.set_role(OWN,"m"); CU.acct_of=lambda c: "m1"
clear(); cb(OWN,"cm:prices"); t=last(OWN)
chk("merchant sees points with the 0.60 factor (30 EGP -> 18)", "١٨ نقطة" in t and "جنيه" not in t, t)
print(t)
chk("merchant: 15 -> 9, 120 -> 72, 60 -> 36", "٩ نقطة" in t and "٧٢ نقطة" in t and "٣٦ نقطة" in t, t)
clear(); cb(OWN,"cm:home"); chk("merchant home has the prices button", "cm:prices" in btns(OWN))
CU.set_role(OWN,"s"); clear(); cb(OWN,"cm:home"); chk("student home has the prices button", "cm:prices" in btns(OWN))
clear(); cb(OWN,"sec:6"); chk("account section has the prices button", "cm:prices" in btns(OWN))
print("ALL PASS",n)
