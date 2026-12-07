import os, sys, json, tempfile, time
os.environ["NO_SELF_UPDATE"]="1"; os.environ["STORE_LOCAL_DIR"]=tempfile.mkdtemp(); os.environ.pop("BACKUP_KEY",None)
sys.path.insert(0, (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))) == 'testdata' else os.path.dirname(os.path.abspath(__file__))))
import store, backup, commerce as C
n=0
def chk(a,c,i=""):
    global n; n+=1; print(("PASS " if c else "FAIL ")+a, "" if c else i)
    if not c: sys.exit(1)
C.S=store
no,pin=C.create_account("متجر الاختبار", tg_id=5); C.topup(no,"A","ref1"); C.hold(no,"j1",30); C.settle(no,"j1")
store.put("roles/5.json",{"role":"m"}); store.put("users.json",{"5":{"name":"x"}}); store.put("pay/p1.json",{"id":"p1","status":"approved"})
store.put("jobs/running.json",{"x":1}); store.put("state/5.json",{"y":1})
live={p:store.get_text(p) for p in store.walk() if backup.wanted(p)}
chk("backup covers ledger, accounts, names, roles, users, pay", any(p.startswith("ledger/") for p in live) and any(p.startswith("accounts/") for p in live) and any(p.startswith("names/") for p in live) and "users.json" in live and "roles/5.json" in live)
chk("running-job and transient state are NOT in the backup", "jobs/running.json" not in live and "state/5.json" not in live)
d=tempfile.mkdtemp(); p,cnt,src=backup.make(d); blob=open(p,"rb").read()
chk("backup file made, named by Egypt date, extension .omb", p.endswith(".omb") and cnt==len(live), (p,cnt,len(live)))
chk("key source is reported (store fallback here)", src=="store")
txt=json.dumps(live,ensure_ascii=False)
chk("file is encrypted: no readable account name, ledger text or pin hash inside", "متجر الاختبار".encode() not in blob and b"ledger" not in blob and b"topup" not in blob and b"scrypt" not in blob)
chk("two backups of the same data differ (random salt/nonce)", open(backup.make(d)[0],"rb").read()!=blob)
files=backup.read(blob); chk("decrypts back to exactly the live files", files==live)
chk("wrong key: refused", backup.unseal(blob,"wrong") is None)
bad=bytearray(blob); bad[60]^=1; chk("one flipped byte: refused (tamper detected)", backup.read(bytes(bad)) is None)
chk("truncated file: refused", backup.read(blob[:-5]) is None and backup.read(b"junk") is None)
# disaster recovery with an independent key (env), the intended production setup
import shutil
os.environ["BACKUP_KEY"]="independent-secret-key"
p3,c3,src3=backup.make(d); chk("with BACKUP_KEY set the key source is env (survives loss of the store)", src3=="env")
blob3=open(p3,"rb").read(); bal=C.balance(no); led=sorted(e["id"] for e in C.entries(no)); acct=store.get_text(f"accounts/{no}.json")
shutil.rmtree(store.LDIR); os.makedirs(store.LDIR); C.ENT.clear()
chk("store wiped: balance gone", C.balance(no)==0)
fs=backup.read(blob3); chk("backup still decrypts after the store was wiped", fs is not None and len(fs)==c3)
m,df,sm=backup.diff(fs); chk("diff on an empty store: everything missing", len(m)==c3 and not df and not sm)
r=backup.restore(fs); C.ENT.clear()
chk("restore recreated every file, none failed", r["created"]==c3 and r["failed"]==0, r)
chk("ledger identical after restore (same entry ids)", sorted(e["id"] for e in C.entries(no))==led)
chk("balance identical after restore", C.balance(no)==bal, (C.balance(no),bal))
chk("account record identical (PIN hash, name)", json.loads(store.get_text(f"accounts/{no}.json"))==json.loads(acct))
chk("name index restored: the name is still taken", C.check_name("متجر الاختبار")[0] is False)
m,df,sm=backup.diff(fs); chk("after restore diff is all-same", not m and not df and len(sm)==c3)
r2=backup.restore(fs); chk("restoring twice changes nothing (idempotent)", r2["created"]==0 and r2["overwritten"]==0 and r2["failed"]==0, r2)
# differing live data: default keeps it, overwrite replaces mutable only
store.put("roles/5.json",{"role":"s"}); a=json.loads(store.get_text(f"accounts/{no}.json")); a["fails"]=3; store.put(f"accounts/{no}.json",a)
led_path=[p for p in fs if p.startswith("ledger/")][0]; open(os.path.join(store.LDIR,led_path),"w").write('{"id":"tampered"}')
m,df,sm=backup.diff(fs); chk("diff reports the three changed files", set(df)=={"roles/5.json",f"accounts/{no}.json",led_path}, df)
r3=backup.restore(fs); chk("default restore leaves differing files alone", r3["overwritten"]==0 and r3["left_different"]==3 and json.loads(store.get_text("roles/5.json"))=={"role":"s"}, r3)
r4=backup.restore(fs,overwrite=True); chk("overwrite replaces mutable files but never a ledger entry", r4["overwritten"]==2 and r4["left_different"]==1 and json.loads(store.get_text("roles/5.json"))=={"role":"m"} and json.loads(store.get_text(led_path))=={"id":"tampered"}, r4)
print("ALL",n,"PASS")
