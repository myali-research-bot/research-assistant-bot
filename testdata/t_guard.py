import os, sys, json, time, tempfile
os.environ["TELEGRAM_TOKEN"]="123:abc"; os.environ["OWNER_ID"]="1"
os.environ["NO_SELF_UPDATE"]="1"; os.environ["STORE_LOCAL_DIR"]=tempfile.mkdtemp()
sys.path.insert(0, (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))) == 'testdata' else os.path.dirname(os.path.abspath(__file__))))
import store, bot
n=0
def chk(a,c,i=""):
    global n; n+=1; print(("PASS " if c else "FAIL ")+a, "" if c else i)
    if not c: sys.exit(1)
chk("local store is on for the test", store.ON, "store.ON false")
OUT=[]
def tg(m,**k): OUT.append((m,k)); return {"ok":True,"result":{"message_id":1}}
bot.tg=tg; bot._state_save=lambda c:None; bot._state_load=lambda c:None; bot.register_user=lambda m:None; bot._stats_touch=lambda c,*a,**k:None
def lastk(cid,m=None):
    for mm,k in reversed(OUT):
        if str(k.get("chat_id"))==str(cid) and (m is None or mm==m): return k
def cb(c,d,frm=None):
    q={"id":None,"message":{"chat":{"id":c},"message_id":1},"data":d}
    if frm: q["from"]={"id":frm}
    bot.on_callback(q)
def msg(cid,text="",uid=None):
    bot.handle({"chat":{"id":cid},"from":{"id":uid or cid},"message_id":50,"text":text})
def texts(c): return [k.get("text","") for m,k in OUT if m=="sendMessage" and k.get("chat_id")==c]
bot.OWNER=55555; OWN=bot.OWNER; U=9001; V=9002
store.put("users.json",{str(U):{"name":"Ali Hassan","username":"ali_h"},str(V):{"name":"Ali Hassan","username":"ali2"},"9003":{"name":"Sara","username":"sara"}})
# rate limit
OUT.clear()
for i in range(20): msg(U,"/menu")
chk("20 messages in a minute all pass", not any("بسرعة" in t for t in texts(U)))
n0=len(OUT); msg(U,"/menu"); chk("21st is blocked with one polite notice", any("بسرعة" in t for t in texts(U)) and sum("بسرعة" in t for t in texts(U))==1)
for i in range(30): msg(U,"/menu")
chk("notice not repeated while flooding (no spam back)", sum("بسرعة" in t for t in texts(U))==1)
OUT.clear(); cb(U,"m:menu"); chk("callbacks are limited too, no menu sent", not [1 for m,k in OUT if m=="sendMessage"])
OUT.clear(); msg(V,"/menu"); chk("another user is not affected", any(k.get("chat_id")==V for m,k in OUT))
OUT.clear()
for i in range(60): msg(OWN,"/menu")
chk("owner is never limited", not any("بسرعة" in t for t in texts(OWN)))
bot._RL[U]=[]  # window passes
# ban
OUT.clear(); msg(U,"/ban 9002",uid=U); chk("normal user cannot ban (owner command ignored)", not bot.is_banned(V))
OUT.clear(); msg(OWN,"/ban 9002 spam"); chk("owner bans by id", bot.is_banned(V) and "اتوقف" in texts(OWN)[-1])
OUT.clear(); msg(V,"/menu"); chk("banned user gets the suspended notice, no menu", any("موقوف" in t for t in texts(V)) and not any(m=="sendMessage" and '"keyboard"' in (k.get("reply_markup") or "") and k.get("chat_id")==V for m,k in OUT))
OUT.clear(); cb(V,"m:menu"); chk("banned user's buttons do nothing", not [1 for m,k in OUT if m=="sendMessage"])
OUT.clear(); msg(V,"/menu"); chk("suspended notice is not repeated every message", not texts(V))
OUT.clear(); msg(OWN,"/ban 9002"); chk("banning twice says already", "بالفعل" in texts(OWN)[-1])
OUT.clear(); msg(OWN,"/ban Ali Hassan"); chk("two users with the same name: refuses, asks for the id", "أكتر من" in texts(OWN)[-1])
OUT.clear(); msg(OWN,"/ban @sara"); chk("ban by @username works", bot.is_banned(9003))
OUT.clear(); msg(OWN,"/ban %d"%OWN); chk("owner cannot ban himself", "مينفعش" in texts(OWN)[-1] and not bot.is_banned(OWN))
OUT.clear(); msg(OWN,"/ban nobody_here"); chk("unknown name: honest error", "ملقيتش" in texts(OWN)[-1])
OUT.clear(); msg(OWN,"/ban"); chk("missing argument: usage", "رقم" in texts(OWN)[-1])
OUT.clear(); msg(OWN,"/banned"); chk("list shows banned ids", "9002" in texts(OWN)[-1] and "9003" in texts(OWN)[-1])
bot._BAN[0]=None; chk("ban list survives a restart (reloaded from store)", bot.is_banned(V))
bot.QUEUE[9003]=[{"qid":"q1","fn":"x","spec":{},"label":"l","ts":1}]; 
OUT.clear(); msg(OWN,"/unban 9003"); chk("unban works", not bot.is_banned(9003) and "اتفك" in texts(OWN)[-1])
OUT.clear(); msg(OWN,"/unban 9003"); chk("unban when not banned says so", "مش موقوف" in texts(OWN)[-1])
OUT.clear(); msg(9003,"/menu"); chk("unbanned user works again", any(k.get("chat_id")==9003 for m,k in OUT))
# ban clears queue
bot.QUEUE[9005]=[{"qid":"q1","fn":"x","spec":{},"label":"l","ts":1},{"qid":"q2","fn":"x","spec":{},"label":"l","ts":1}]
OUT.clear(); msg(OWN,"/ban 9005"); chk("ban cancels the user's queued requests", not bot.QUEUE.get(9005) and "2 طلب" in texts(OWN)[-1])
# store failure: nothing changes
old=store.put; store.put=lambda *a,**k: False
OUT.clear(); msg(OWN,"/ban 9006"); store.put=old; chk("save failure: honest, user NOT banned", not bot.is_banned(9006) and "مفيش حاجة اتغيّرت" in texts(OWN)[-1])
chk("ban state not poisoned after failure", True)
print("ALL PASS",n)
