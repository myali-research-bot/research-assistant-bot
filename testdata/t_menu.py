import os, sys, re, json
os.environ["TELEGRAM_TOKEN"]="123:abc"; os.environ["OWNER_ID"]="1"
os.environ["DEB_WIN"]="0"   # the button debounce has its own suite; these suites drive many buttons in a row
sys.path.insert(0, (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))) == 'testdata' else os.path.dirname(os.path.abspath(__file__))))
import bot
bot.RL_MAX = 10**9   # these suites press hundreds of buttons as one user; the limiter has its own suite (t_guard)
n=0
def chk(name,c,info=""):
    global n; n+=1; print(("PASS " if c else "FAIL ")+name, "" if c else info)
    if not c: sys.exit(1)
calls=[]
def tg(m,**k):
    calls.append((m,k))
    if m=="getMe": return {"ok":True,"result":{"username":TG_USER[0]}}
    return {"ok":True}
TG_USER=["tagropa_2026_bot"]
bot.tg=tg
bot.send_banner=lambda cid,caption="": False   # offline suite: never upload a photo here
chk("all command names valid for Telegram (latin lowercase, 1-32)", all(re.fullmatch(r"[a-z0-9_]{1,32}",c) for c,_t,_d in bot.CMDS))
chk("descriptions 3-256 chars and Arabic", all(3<=len(t)<=256 and re.search("[\u0600-\u06FF]",t) for _c,t,_d in bot.CMDS))
chk("no duplicate commands", len({c for c,_t,_d in bot.CMDS})==len(bot.CMDS))
chk("at most 100 commands", len(bot.CMDS)<=100)
chk("no owner-only command listed to everyone", not any(c in ("stats","health") for c,_t,_d in bot.CMDS))
ok=bot.setup_menu()
ms=[m for m,k in calls]
chk("test bot: setMyCommands + setChatMenuButton(commands) called", ok and "setMyCommands" in ms and "setChatMenuButton" in ms, ms)
mb=[k for m,k in calls if m=="setChatMenuButton"][0]; chk("menu button type is commands", json.loads(mb["menu_button"])=={"type":"commands"})
cmds=json.loads([k for m,k in calls if m=="setMyCommands"][0]["commands"]); chk("sent list has all commands", len(cmds)==len(bot.CMDS))
calls.clear(); TG_USER[0]="Office_Master_2026_bot"; ok=bot.setup_menu()
chk("real bot: menu is set (owner approved 51081587)", ok is True and "setMyCommands" in [m for m,k in calls], [m for m,k in calls])
TG_USER[0]="some_other_bot"; calls.clear(); chk("any other bot: nothing changed", bot.setup_menu() is False and [m for m,k in calls]==["getMe"])
os.environ["MENU_BUTTON"]="1"; calls.clear(); chk("env switch turns it on for the real bot later", bot.setup_menu() is True); del os.environ["MENU_BUTTON"]
# routing: every mapped command reaches a screen (a message is sent), in a fresh chat
bot.register_user=lambda m:None; bot._stats_touch=lambda c,*a,**k:None
bad=[]
for c,t,d in bot.CMDS:
    if not d: continue
    calls.clear(); bot.state.clear()
    try: bot.handle({"chat":{"id":77},"from":{"id":77},"message_id":1,"text":"/"+c})
    except Exception as e: bad.append((c,repr(e))); continue
    if not [m for m,k in calls if m in ("sendMessage","editMessageText")]: bad.append((c,"no message"))
chk("every command opens its screen like the button", not bad, bad)
calls.clear(); bot.handle({"chat":{"id":77},"from":{"id":77},"message_id":1,"text":"/translate@Some_bot"}); chk("/cmd@botname form works", any(m=="sendMessage" for m,k in calls))
calls.clear(); bot.handle({"chat":{"id":77},"from":{"id":77},"message_id":1,"text":"/stats"}); chk("/stats for a non-owner still just shows the menu (unchanged)", any(m=="sendMessage" for m,k in calls))
print("ALL",n,"PASS")
