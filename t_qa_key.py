"""Backup key: independent BACKUP_KEY env, fallback for old store-key backups, wrong key refused. Uses throwaway test keys only."""
import os,sys,json,tempfile; sys.path.insert(0, (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))) == 'testdata' else os.path.dirname(os.path.abspath(__file__))))
os.environ.pop("BACKUP_KEY",None)
import backup, store
class Fake:
    ON=True
    def __init__(s): s.f={}
    def get(s,p,default=None): return json.loads(s.f[p]) if p in s.f else default
    def put(s,p,d): s.f[p]=json.dumps(d); return True
    def create(s,p,d):
        if p in s.f: return "exists"
        s.f[p]=json.dumps(d); return True
    def walk(s): return list(s.f)
    def get_text(s,p): return s.f.get(p)
    def listdir(s,x): return []
F=Fake(); backup.store=F
F.put("accounts/1.json",{"no":"1"}); F.put("ledger/a/1.json",{"x":1})
ok=0;n=0
def chk(name,c):
    global ok,n; n+=1; ok+=bool(c); print(("PASS " if c else "FAIL ")+name)
d=tempfile.mkdtemp()
p,cnt,src=backup.make(d); chk("no env key: store key used",src=="store" and cnt>=1)
old=open(p,"rb").read()
os.environ["BACKUP_KEY"]="test-key-A-"+"x"*30
p2,cnt2,src2=backup.make(d); chk("env key set: env key used",src2=="env")
new=open(p2,"rb").read()
chk("new backup opens with env key",backup.read(new) is not None)
chk("old store-key backup still opens after the env key is introduced",backup.read(old) is not None)
os.environ["BACKUP_KEY"]="test-key-B-"+"y"*30
chk("a different env key cannot open the env-key backup (store key is not enough)",backup.read(new) is None)
os.environ["BACKUP_KEY"]="test-key-A-"+"x"*30
b=bytearray(new); b[len(b)//2]^=1
chk("tampered backup refused",backup.read(bytes(b)) is None)
F.f.pop("backup_key.json",None)
chk("env key alone opens the env-key backup even if the store (and its key) is lost",backup.read(new) is not None)
print(f"TOTAL {ok}/{n}","ALL PASS" if ok==n else "FAILURES")
