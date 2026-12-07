import os,sys,time,tempfile
os.environ["TELEGRAM_TOKEN"]="123:abc"; os.environ["OWNER_ID"]="1"; os.environ["NO_SELF_UPDATE"]="1"; os.environ["STORE_LOCAL_DIR"]=tempfile.mkdtemp()
sys.path.insert(0, (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))) == 'testdata' else os.path.dirname(os.path.abspath(__file__)))); import bot
n=0
def chk(a,c,i=""):
    global n; n+=1; print(("PASS " if c else "FAIL ")+a,"" if c else i)
    if not c: sys.exit(1)
t0=time.time()-5
a={"pct":3,"last":"ترجمة","generic":True,"pages":0}
s=bot.status_text(a,t0,60)
chk("no percentage without a measured part count", "%" not in s and "٪" not in s and "░" not in s, s)
chk("the stage and the elapsed time are always there", "ترجمة" in s and "مضى ٠:٠٥" in s, s)   # one digit set everywhere: Arabic-Indic
chk("nothing pretends to estimate before anything is measured", "المتبقي" not in s, s)
a.update(parts=(2,10),tw0=time.time()-40)
s=bot.status_text(a,t0,60)
chk("the percentage comes from the real parts: 2 of 10 is 20%", "٢٠٪" in s and "(٢ من ١٠)" in s, s)
import re; AR2EN=str.maketrans("٠١٢٣٤٥٦٧٨٩","0123456789")
m=re.search(r"المتبقي تقريباً (\S+) د (\S+) ث",s); sec=int(m.group(1).translate(AR2EN))*60+int(m.group(2).translate(AR2EN)) if m else -1
chk("ETA from real speed: 2 of 10 done in 40s -> about 160s left", m and 140<=sec<=200, s)
a.update(parts=(10,10)); s=bot.status_text(a,t0,60)
chk("the last part reads 100% and makes no stale estimate", "١٠٠٪" in s and "لحظات" in s, s)
chk("the clock alone never moves the number", "%" not in bot.status_text({"pct":99,"generic":True},time.time()-600,60) and "٪" not in bot.status_text({"pct":99,"generic":True},time.time()-600,60))
chk("the bar still fills with the measured percentage", "▓▓░░░░░░░░" in bot.status_text({"parts":(2,10),"tw0":time.time()},t0,60))
print("ALL PASS",n)
