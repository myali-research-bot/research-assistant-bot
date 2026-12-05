import os, sys, json, tempfile, shutil, time
import os as _os
_B=tempfile.mkdtemp()
_os.environ["TELEGRAM_TOKEN"]="123:abc"; _os.environ["OWNER_ID"]="1"; _os.environ["NO_SELF_UPDATE"]="1"; _os.environ["BACKUP_KEY"]="indep-key"
# a restore only exists where a write can be all-or-nothing, so this test runs on the sqlite backend, with a throwaway
# signing key so the archive it makes carries a real receipt (nothing here is real data or a real key)
_os.environ["STORE_BACKEND"]="sqlite"; _os.environ["STORE_SQLITE"]=_os.path.join(_B,"state.db")
_os.environ["RECEIPTS_DIR"]=_os.path.join(_B,"receipts"); _os.environ["SIGN_KEYS_DIR"]=_os.path.join(_B,"receipts","keys")
_os.environ["SIGN_KEY_PATH"]=_os.path.join(_B,"sign.pem"); _os.environ["ANCHOR_OUTBOX"]=_os.path.join(_B,"anchor","outbox.jsonl")
_os.environ["ALERTS_DIR"]=_os.path.join(_B,"alerts")
_os.makedirs(_os.environ["RECEIPTS_DIR"]); _os.makedirs(_os.path.dirname(_os.environ["ANCHOR_OUTBOX"]))
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization as _ser
with open(_os.environ["SIGN_KEY_PATH"],"wb") as _f:
    _f.write(Ed25519PrivateKey.generate().private_bytes(_ser.Encoding.PEM,_ser.PrivateFormat.PKCS8,_ser.NoEncryption()))
_os.chmod(_os.environ["SIGN_KEY_PATH"],0o600)
sys.path.insert(0,'/tmp/fix')
import store, bot, backup, commerce as C
n=0
def chk(a,c,i=""):
    global n; n+=1; print(("PASS " if c else "FAIL ")+a, "" if c else i)
    if not c: sys.exit(1)
OUT=[]; SENT=[]
def tg(m,**k): OUT.append((m,k)); return {"ok":True,"result":{"message_id":1}}
bot.tg=tg; bot._state_save=lambda c:None; bot._state_load=lambda c:None; bot.register_user=lambda m:None; bot._stats_touch=lambda c,*a,**k:None
KEEP={}
def fake_sendfile(cid,path,cap=""):
    SENT.append((cid,path,cap)); KEEP[len(SENT)]=open(path,"rb").read(); return True
bot.sendfile=fake_sendfile
def texts(cid): return [k.get("text","") for m,k in OUT if m in("sendMessage","editMessageText") and str(k.get("chat_id"))==str(cid)]
def btns(cid):
    for m,k in reversed(OUT):
        if m in("sendMessage","editMessageText") and str(k.get("chat_id"))==str(cid) and k.get("reply_markup"): return [b["callback_data"] for r in json.loads(k["reply_markup"])["inline_keyboard"] for b in r]
    return []
def cb(c,d): bot.on_callback({"id":None,"from":{"id":c},"message":{"chat":{"id":c},"message_id":1},"data":d})   # a real callback always carries from.id
def say(c,t,**kw):
    m={"chat":{"id":c},"from":{"id":c},"message_id":1,"text":t}; m.update(kw); bot.handle(m)
C.S=store
no,pin=C.create_account("تاجر النسخ",tg_id=9); C.topup(no,"A","r1"); C.hold(no,"j",40); C.settle(no,"j"); store.put("roles/9.json",{"role":"m"})
bal=C.balance(no)
say(55,"/backup"); chk("normal user /backup: nothing sent", not SENT)
cb(55,"bk:now"); chk("normal user backup button: nothing sent", not SENT)
say(1,"/backup"); chk("owner /backup sends one .omb file to the owner", len(SENT)==1 and SENT[0][0]==1 and SENT[0][1].endswith(".omb"))
chk("caption tells how to restore, key source env (independent)", "/restore" in SENT[0][2] and "مش مستقل" not in SENT[0][2])
chk("manual backup does not count as the daily one", store.get("backup_state.json",None) is None)
# daily scheduler
bot.BK_HOUR=0; SENT.clear(); bot._BK_LAST[0]=0; bot.backup_tick(); chk("daily tick sends one backup and records the day", len(SENT)==1 and store.get("backup_state.json")["last"]==bot._egy_day())
bot._BK_LAST[0]=0; bot.backup_tick(); chk("second tick the same day sends nothing", len(SENT)==1)
store.put("backup_state.json",{"last":"2000-01-01"}); bot._BK_LAST[0]=time.time(); bot.backup_tick(); chk("throttle: no second attempt within 30 minutes", len(SENT)==1)
bot._BK_LAST[0]=0; bot.backup_tick(); chk("a new day sends again", len(SENT)==2)
bot.BK_HOUR=23; store.put("backup_state.json",{"last":"2000-01-01"}); bot._BK_LAST[0]=0; SENT.clear()
import time as _t; real=_t.gmtime
bot.time.gmtime=lambda t=None: real(1796245410) if False else real(t)   # keep real clock
bot.backup_tick() if int(time.strftime("%H",time.gmtime(time.time()+7200)))<23 else None
chk("before the configured hour nothing is sent", not SENT or int(time.strftime("%H",time.gmtime(time.time()+7200)))>=23)
bot.BK_HOUR=0
# failed delivery: alert, not marked done
bot.sendfile=lambda cid,path,cap="": False
store.put("backup_state.json",{"last":"2000-01-01"}); bot._BK_LAST[0]=0; OUT.clear(); bot.backup_tick()
chk("failed delivery alerts the owner and the day is NOT marked done", any("اتبعتش" in t for t in texts(1)) and store.get("backup_state.json")["last"]=="2000-01-01")
bot.sendfile=fake_sendfile
# store error while collecting: alert, nothing sent
real_get=store.get_text; store.get_text=lambda p: None
real_snap=store.snapshot; store.snapshot=lambda: (_ for _ in ()).throw(RuntimeError("unreadable store"))   # on sqlite the archive comes from one snapshot, not from get_text
OUT.clear(); SENT.clear(); ok=bot.backup_now(); chk("unreadable store: no half backup is sent, owner alerted", ok is False and not SENT and any("فشل" in t for t in texts(1)))
store.get_text=real_get; store.snapshot=real_snap
# disaster + restore through the bot
SENT.clear(); bot.backup_now(manual=True); blob=KEEP[len(SENT)]; NAME=os.path.basename(SENT[-1][1])   # the bytes and the name of ONE archive, as Telegram gives them back
led=sorted(e["id"] for e in C.entries(no))
[store.delete(p) for p in store.walk()]; C.ENT.clear()
chk("store wiped: balance zero", C.balance(no)==0)
bot.download=lambda fid: blob
NAME=os.path.basename(SENT[0][1])   # Telegram gives the archive back under its own name, and a receipt vouches for a name
def doc(name=None,size=1000): return {"document":{"file_id":"f","file_name":name or NAME,"file_size":size},"caption":"/restore"}
OUT.clear(); say(55,"",**doc()); chk("normal user /restore with a file: ignored (menu only)", not any("معاينة" in t for t in texts(55)))
OUT.clear(); say(1,"",**doc("x.txt")); chk("wrong file type refused", any(".omb" in t for t in texts(1)))
bot.download=lambda fid: blob[:-3]; OUT.clear(); say(1,"",**doc()); chk("damaged file refused, nothing changed", any("مش سليم" in t for t in texts(1)) and C.balance(no)==0)
bad=bytearray(blob); bad[70]^=1; bot.download=lambda fid: bytes(bad); OUT.clear(); say(1,"",**doc()); chk("tampered file refused", any("مش سليم" in t for t in texts(1)))
bot.download=lambda fid: blob; OUT.clear(); say(1,"",**doc()); chk("preview shows counts and choice buttons, nothing restored yet", any("معاينة" in t for t in texts(1)) and C.balance(no)==0 and any(b.startswith("bk:m:") for b in btns(1)))
rid=[b for b in btns(1) if b.startswith("bk:m:")][0].split(":",2)[2]
OUT.clear(); cb(55,f"bk:m:{rid}"); chk("normal user cannot press the restore button", C.balance(no)==0)
OUT.clear(); cb(1,f"bk:m:{rid}"); C.ENT.clear(); chk("owner restores: balance and ledger identical", C.balance(no)==bal and sorted(e["id"] for e in C.entries(no))==led and any("تم الاسترجاع" in t for t in texts(1)), (C.balance(no),bal))
time.sleep(0.9)   # past the 0.7 s double-tap window: this is a real second press, not a duplicate event
OUT.clear(); cb(1,f"bk:m:{rid}"); chk("same preview cannot be used twice", any("انتهت" in t for t in texts(1)))
OUT.clear(); cb(1,"bk:m:nope"); chk("forged restore id refused", any("انتهت" in t for t in texts(1)))
# login still works after restore with the same PIN hash
r=C.login("تاجر النسخ","x"*8,9); chk("restored account: a wrong PIN is refused", r[0]!="ok", r)
r=C.login("تاجر النسخ",pin,9); chk("restored account: the ORIGINAL PIN still logs in (hash restored intact)", r[0]=="ok", r)
# stats screen carries the button, owner only
OUT.clear(); bot.stats_screen(1); chk("stats screen has the backup button", "bk:now" in btns(1))
print("ALL",n,"PASS")
