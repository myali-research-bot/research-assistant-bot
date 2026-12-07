"""QA: corrupt, empty, huge and mislabeled files through file translation. A file must either translate or return an honest message with NO files (so no charge); it must never raise or hang."""
import sys,os,json,time,zipfile,shutil; sys.path.insert(0, (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))) == 'testdata' else os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0,'/tmp/ft')
import filetr, docx
def ask(prompt, jm=False):
    arr=json.loads(prompt[prompt.index("["):]) if jm else None
    return ["«"+x+"»" for x in arr]
conv=lambda d,p,wd:{"files":[],"text":"x"}
ocr=lambda p:""
D="/tmp/qaf/w"; shutil.rmtree(D,ignore_errors=True); os.makedirs(D)
def mk(name,data): p=os.path.join(D,name); open(p,"wb").write(data); return p
cases={}
cases["empty .docx"]=mk("e.docx",b"")
cases["garbage .docx"]=mk("g.docx",os.urandom(5000))
cases["text renamed .xlsx"]=mk("t.xlsx",b"hello world")
cases["zip with no content as .pptx"]=None
z=os.path.join(D,"z.pptx")
with zipfile.ZipFile(z,"w") as f: f.writestr("a.txt","x")
cases["zip with no content as .pptx"]=z
cases["truncated real docx"]=None
d=docx.Document(); [d.add_paragraph("Paragraph number %d with some words."%i) for i in range(50)]; rp=os.path.join(D,"r.docx"); d.save(rp)
b=open(rp,"rb").read(); cases["truncated real docx"]=mk("tr.docx",b[:len(b)//2])
cases["empty .txt"]=mk("e.txt",b"")
cases["binary .txt"]=mk("b.txt",os.urandom(20000))
cases["non-utf8 .txt"]=mk("n.txt","مرحبا".encode("cp1256")*50)
cases["huge .txt (6 MB)"]=mk("h.txt",(b"Hello world. "*20)*(6*1024*1024//260))
cases["unknown extension"]=mk("x.exe",b"MZ\x90")
cases["no extension"]=mk("noext",b"abc")
cases["fake pdf"]=mk("f.pdf",b"%PDF-1.4 garbage")
cases["fake png"]=mk("f.png",b"notpng")
ok=0
for name,p in cases.items():
    t0=time.time()
    try:
        r=filetr.translate_file(p,"Italiano",ask,os.path.join(D,"o_"+os.path.basename(p)),convert=conv,ocr=ocr)
        files=[x["path"] for x in r.get("files",[]) if os.path.exists(x["path"]) and os.path.getsize(x["path"])>0]
        good=isinstance(r,dict) and (bool(files) or (not r.get("files") and bool(r.get("text"))))
        res=("files:%d"%len(files) if files else "no files, msg: "+r.get("text","")[:50])
    except Exception as e:
        good=False; res="RAISED "+repr(e)[:80]
    dt=time.time()-t0; good=good and dt<60
    ok+=good; print(("PASS " if good else "FAIL ")+name+f" ({dt:.1f}s) -> "+res)
print(f"TOTAL {ok}/{len(cases)}", "ALL PASS" if ok==len(cases) else "FAILURES")
