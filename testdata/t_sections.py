import os, sys, json
os.environ["TELEGRAM_TOKEN"]="123:abc"; os.environ["OWNER_ID"]="1"
sys.path.insert(0,'/tmp/fix')
import bot
bot.RL_MAX = 10**9   # these suites press hundreds of buttons as one user; the limiter has its own suite (t_guard)
n=0
def chk(a,c,i=""):
    global n; n+=1; print(("PASS " if c else "FAIL ")+a, "" if c else i)
    if not c: sys.exit(1)
OUT=[]
def tg(m,**k): OUT.append((m,k)); return {"ok":True,"result":{"message_id":len(OUT)}}
bot.tg=tg; bot._state_save=lambda c:None; bot._state_load=lambda c:None; bot.register_user=lambda m:None; bot._stats_touch=lambda c,*a,**k:None
def btn(cid):
    for m,k in reversed(OUT):
        if str(k.get("chat_id"))==str(cid) and k.get("reply_markup"): return [(b["text"],b["callback_data"]) for r in json.loads(k["reply_markup"])["inline_keyboard"] for b in r]
    return []
def txt(cid): return [k.get("text","") for m,k in OUT if str(k.get("chat_id"))==str(cid) and m in("sendMessage","editMessageText")][-1]
def cb(cid,d): bot.on_callback({"id":None,"message":{"chat":{"id":cid},"message_id":1},"data":d})
U=9
OUT.clear(); bot.menu(U); b=btn(U)
chk("main menu has exactly 6 section buttons", [d for _t,d in b if d.startswith("sec:")]==[f"sec:{i}" for i in range(1,7)] and len([1 for _t,d in b if d.startswith(("t:","o:"))])==0)
chk("first section is named أبحاث ورسائل", any("أبحاث ورسائل" in t for t,_d in b))
expect={1:{"t:research","t:master","t:phd"},2:{"o:trans","o:rewrite","o:sum","o:grammar"},3:{"o:convert","o:format","o:cite","o:sim"},4:{"o:pptx","o:quiz","o:cv"},5:{"o:transcribe","o:history"},6:{"m:help","m:report"}}
allseen=set()
for i,e in expect.items():
    OUT.clear(); cb(U,f"sec:{i}"); got={d for _t,d in btn(U)}
    chk(f"section {i} lists its services", e<=got, got); allseen|=got
    chk(f"section {i} has back + menu buttons", "m:menu" in got and "m:back" in got, got)
chk("owner-only stats not shown to a normal user", "m:stats" not in allseen)
OUT.clear(); cb(1,"sec:6"); chk("owner sees stats in the account section", "m:stats" in {d for _t,d in btn(1)})
# every old destination is still reachable from some section and still opens its screen
old=["t:research","t:master","t:phd","o:trans","o:rewrite","o:sum","o:grammar","o:convert","o:format","o:cite","o:sim","o:pptx","o:quiz","o:cv","o:transcribe","o:history","m:help","m:report"]
chk("all 18 old menu destinations reachable", set(old)<=allseen)
for d in old:
    OUT.clear(); bot.state.pop(U,None); cb(U,d); chk(f"old button {d} still opens a screen", any(str(k.get('chat_id'))==str(U) for m,k in OUT))
OUT.clear(); cb(U,"sec:9"); chk("bad section id falls back to the menu", "sec:1" in {d for _t,d in btn(U)})
OUT.clear(); cb(U,"sec:2"); cb(U,"m:back"); chk("back from a section returns to the main menu", "sec:1" in {d for _t,d in btn(U)})
order=[c for c,_t,_d in bot.CMDS]; chk("command list follows the section order", order==["menu","research","master","phd","translate","rewrite","summary","grammar","convert","format","cite","similarity","slides","quiz","cv","transcribe","history","help","report"], order)
print("ALL",n,"PASS")
