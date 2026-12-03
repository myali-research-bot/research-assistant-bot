import os,sys,time,tempfile
os.environ["TELEGRAM_TOKEN"]="123:abc"; os.environ["OWNER_ID"]="1"; os.environ["NO_SELF_UPDATE"]="1"; os.environ["STORE_LOCAL_DIR"]=tempfile.mkdtemp()
sys.path.insert(0,'/tmp/fix'); import bot
n=0
def chk(a,c,i=""):
    global n; n+=1; print(("PASS " if c else "FAIL ")+a,"" if c else i)
    if not c: sys.exit(1)
t0=time.time()-5
a={"pct":3,"last":"ترجمة","generic":True,"pages":0}
s=bot.status_text(a,t0,60); chk("non-research job never mentions the research wording", "البحث" not in s and "░" in s and "%" in s, s)
chk("shows elapsed time", "مضى 0:05" in s, s)
a.update(parts=(2,10),tw0=time.time()-40,pct=20); s=bot.status_text(a,t0,60)
import re; m=re.search(r"المتبقي تقريباً (\d+) د (\d+) ث",s); sec=int(m.group(1))*60+int(m.group(2)) if m else -1
chk("ETA from real speed: 2 of 10 done in 40s -> about 160s+20 left", m and 150<=sec<=200, s)
a.update(parts=(10,10),pct=95); s=bot.status_text(a,t0,60); chk("last part: no stale long estimate", "المتبقي تقريباً 0 د" in s or "لحظات" in s, s)
r={"pct":3,"last":"x","pages":10}; chk("research wording unchanged for research", "البحث" in bot.status_text(r,t0,60))
bar=lambda p: bot.status_text({"pct":p,"generic":True},time.time(),60).split("\n")[1]
chk("bar fills with percent", bar(50).startswith("▓▓▓▓▓░░░░░") and bar(3).startswith("░░░░░░░░░░"), (bar(50),bar(3)))
print("ALL PASS",n)
