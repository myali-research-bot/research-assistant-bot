import os, sys, json
os.environ["TELEGRAM_TOKEN"]="123:abc"; os.environ["OWNER_ID"]="1"
os.environ["DEB_WIN"]="0"   # the button debounce has its own suite; these suites drive many buttons in a row
sys.path.insert(0, (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))) == 'testdata' else os.path.dirname(os.path.abspath(__file__))))
import bot
bot.RL_MAX = 10**9   # these suites press hundreds of buttons as one user; the limiter has its own suite (t_guard)
n=0
def chk(a,c,i=""):
    global n; n+=1; print(("PASS " if c else "FAIL ")+a, "" if c else i)
    if not c: sys.exit(1)
OUT=[]
def tg(m,**k): OUT.append((m,k)); return {"ok":True,"result":{"message_id":len(OUT)}}
bot.tg=tg; bot._state_save=lambda c:None; bot._state_load=lambda c:None; bot.register_user=lambda m:None; bot._stats_touch=lambda c,*a,**k:None
bot.send_banner=lambda cid,caption="": False   # offline suite: never upload a photo here
_LAYER = bot.CU.layer_on
def rows_of(cid):
    for m,k in reversed(OUT):
        if str(k.get("chat_id"))==str(cid) and k.get("reply_markup"):
            try: return json.loads(k["reply_markup"])["inline_keyboard"]
            except Exception: return []
    return []
def btn(cid): return [(b["text"],b["callback_data"]) for r in rows_of(cid) for b in r]
def txt(cid): return [k.get("text","") for m,k in OUT if str(k.get("chat_id"))==str(cid) and m in("sendMessage","editMessageText")][-1]
def cb(cid,d): bot.on_callback({"id":None,"message":{"chat":{"id":cid},"message_id":1},"data":d})
U=9

# ---- the front page: two columns, the services first, the account block last, every section behind «كل الخدمات»
OUT.clear(); bot.menu(U); b=btn(U); front=[d for _t,d in b]
chk("front page has no section buttons (they moved behind «كل الخدمات»)", not [d for d in front if d.startswith("sec:")], front)
chk("front page is two buttons per row", all(len(r)==2 for r in rows_of(U)[:5]), rows_of(U)[:5])
chk("front page carries the ten services of the mockup", [d for d in front if d in ("t:research","m:thesis","o:trans","o:grammar","o:transcribe","m:ocr","o:convert","o:sum","o:sim","o:cite")]==
    ["t:research","m:thesis","o:trans","o:grammar","o:transcribe","m:ocr","o:convert","o:sum","o:sim","o:cite"], front)
bot.CU.layer_on = lambda cid: True      # the customer's real view: the account/payment layer is on
OUT.clear(); bot.menu(U); front=[d for _t,d in btn(U)]
chk("services and account are separated by a label that is not a service", "m:noop" in front and front.index("m:noop")>front.index("t:research") and front.index("cm:bal")>front.index("m:noop"), front)
chk("the account block ends the menu", front[-7:]==["cm:bal","o:history","cm:prices","cm:invite","cm:home","m:report","m:help"], front[-7:])
chk("owner-only stats not shown to a normal user", "m:stats" not in front)
bot.CU.layer_on = lambda cid: False     # with the payment layer off, no account button that could only refuse
OUT.clear(); bot.menu(U); off=[d for _t,d in btn(U)]
chk("with the layer off the account block keeps only what works", not {"cm:home","cm:bal","cm:invite"}&set(off) and {"o:history","m:help","m:report"}<=set(off), off)
bot.CU.layer_on = _LAYER

# ---- «كل الخدمات» is the old section grid, unchanged
OUT.clear(); cb(U,"m:all"); sec=[d for _t,d in btn(U) if d.startswith("sec:")]
chk("«كل الخدمات» opens the six sections", sec==[f"sec:{i}" for i in range(1,7)], sec)
chk("first section is named أبحاث ورسائل", any("أبحاث ورسائل" in t for t,_d in btn(U)))

expect={1:{"t:research","t:master","t:phd"},2:{"o:trans","o:rewrite","o:sum","o:grammar"},3:{"o:convert","o:format","o:cite","o:sim"},4:{"o:pptx","o:quiz","o:cv"},5:{"o:transcribe","o:history"},6:{"m:help","m:report"}}
allseen=set()
for i,e in expect.items():
    OUT.clear(); cb(U,f"sec:{i}"); got={d for _t,d in btn(U)}
    chk(f"section {i} lists its services", e<=got, got); allseen|=got
    chk(f"section {i} has back + menu buttons", "m:menu" in got and "m:back" in got, got)
chk("owner-only stats not shown to a normal user", "m:stats" not in allseen)
OUT.clear(); cb(1,"sec:6"); chk("owner sees stats in the account section", "m:stats" in {d for _t,d in btn(1)})

# ---- nothing the bot could do before is unreachable now
old=["t:research","t:master","t:phd","o:trans","o:rewrite","o:sum","o:grammar","o:convert","o:format","o:cite","o:sim","o:pptx","o:quiz","o:cv","o:transcribe","o:history","m:help","m:report"]
OUT.clear(); bot.menu(U); front=set(d for _t,d in btn(U))
chk("all 18 old menu destinations reachable from the front page or one tap behind it", set(old)<=allseen|front, set(old)-(allseen|front))
for d in old:
    OUT.clear(); bot.state.pop(U,None); cb(U,d); chk(f"old button {d} still opens a screen", any(str(k.get('chat_id'))==str(U) for m,k in OUT))

# ---- the two new screens behind the front page
OUT.clear(); cb(U,"m:thesis"); chk("thesis screen offers master and phd", {"t:master","t:phd"}<={d for _t,d in btn(U)}, btn(U))
OUT.clear(); cb(U,"m:ocr"); chk("OCR screen tells the customer to send the file", "ابعت صورة" in txt(U) and any(str(k.get('chat_id'))==str(U) for m,k in OUT))

# ---- navigation
OUT.clear(); cb(U,"sec:9"); chk("bad section id falls back to the menu", "t:research" in {d for _t,d in btn(U)}, btn(U))
OUT.clear(); cb(U,"m:all"); cb(U,"sec:2"); cb(U,"m:back"); chk("back from a section returns to «كل الخدمات»", "sec:1" in {d for _t,d in btn(U)}, btn(U))
order=[c for c,_t,_d in bot.CMDS]; chk("command list follows the section order", order==["menu","research","master","phd","translate","rewrite","summary","grammar","convert","format","cite","similarity","slides","quiz","cv","transcribe","history","help","report"], order)
print("ALL",n,"PASS")
