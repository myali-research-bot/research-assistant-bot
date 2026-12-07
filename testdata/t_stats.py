import os, sys, json, time
os.environ["TELEGRAM_TOKEN"]="123:abc"; os.environ["OWNER_ID"]="1"
sys.path.insert(0, (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))) == 'testdata' else os.path.dirname(os.path.abspath(__file__))))
import bot
n=0
def chk(a,c,i=""):
    global n; n+=1; print(("PASS " if c else "FAIL ")+a, "" if c else i)
    if not c: sys.exit(1)
OUT=[]
def tg(m,**k): OUT.append((m,k)); return {"ok":True,"result":{"message_id":1}}
bot.tg=tg; bot._state_save=lambda c:None; bot._state_load=lambda c:None; bot.register_user=lambda m:None
bot._stats_touch=lambda c,*a,**k:None
bot.store.ON=True
today=bot._stats_day()
bot._STATS={"v":2,"features":{"summarize":11,"transcribe":7,"job":3,"convert":2,"report":2,"format":1,"translate":1},"days":{today:{"new":{"1","2"},"active":{"1","2","3"},"uses":27}}}
USERS={"1":{"name":"M a h m o u d","username":"","ts":3},"2":{"name":"Ali","username":"ali_x","ts":2},"3":{"name":"","username":"","ts":1}}
R={"stars":{"other":{"1":1},"job":{"5":1},"transcribe":{"5":1}},"entries":[{"type":"problem","kind":"other","text":"بطيء","stars":1},{"type":"inquiry","kind":"job","text":"عايز اعرف السعر","stars":4}]}
REPS={"7":{"cid":"1","ts":time.time(),"text":"اريد الدعم"}}
bot._RATINGS[0]=R
bot.store.get=lambda k,*a,**kw:{"users.json":USERS,"reports.json":REPS}.get(k)
def lastmsg(cid):
    for m,k in reversed(OUT):
        if str(k.get("chat_id"))==str(cid) and m in("sendMessage","editMessageText"): return k
def btns(k): return [(b["text"],b["callback_data"]) for r in json.loads(k["reply_markup"])["inline_keyboard"] for b in r]
def cb(c,d): bot.on_callback({"id":None,"message":{"chat":{"id":c},"message_id":1},"data":d})
bot.handle({"chat":{"id":1},"from":{"id":1},"message_id":1,"text":"/stats"})
k=lastmsg(1); home=k["text"]; b=dict((d,t) for t,d in btns(k))
chk("home has 5 section buttons + reports", all(f"st:{x}" in b for x in("users","svc","week","prob","rate")) and "rp:list" in b)
chk("home is short", len(home)<400)
print(home)
allt=home
for sec in("users","svc","week","prob","rate"):
    OUT.clear(); cb(1,"st:"+sec); k=lastmsg(1); t=k["text"]; allt+=t
    print("-----",sec); print(t)
    chk(f"{sec}: has back button", "st:home" in [d for _t,d in btns(k)])
    chk(f"{sec}: under limit", len(t)<3500)
    chk(f"{sec}: no slash date pairs, no ascii digits", "/" not in t.replace(" / ","").replace("صوت/صورة","") and not any(c in "0123456789" for c in t.replace("@","")) , t)
    chk(f"{sec}: no english 'other'", "other" not in t.lower())
    chk(f"{sec}: every non-empty line starts with RLM", all(l.startswith("\u200f") for l in t.split("\n") if l))
chk("blank line between sections of text", "\n\n" in allt)
OUT.clear(); cb(1,"st:home"); chk("back returns to the summary", "st:users" in [d for _t,d in btns(lastmsg(1))])
OUT.clear(); cb(55,"st:users"); k=lastmsg(55); chk("non-owner gets the menu, not stats", "st:users" not in str(k.get("reply_markup")) and "إحصائيات" not in k["text"])
OUT.clear(); cb(1,"st:zzz"); chk("unknown section falls to the summary", "st:users" in [d for _t,d in btns(lastmsg(1))])
print("ALL",n,"PASS")
