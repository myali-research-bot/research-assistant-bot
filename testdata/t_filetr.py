import os,sys,json,subprocess,tempfile
sys.path.insert(0, (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))) == 'testdata' else os.path.dirname(os.path.abspath(__file__)))); os.makedirs('/tmp/ft',exist_ok=True); os.chdir('/tmp/ft')
subprocess.run([sys.executable,os.path.join(os.path.dirname(os.path.abspath(__file__)), 'testdata_mk_samples.py')],check=True)
subprocess.run(["soffice","--headless","--convert-to","pdf","s.docx"],capture_output=True); os.replace("s.pdf","sp.pdf")
import filetr, docx, openpyxl, modB_convert
from pptx import Presentation
n=0
def chk(a,c,i=""):
    global n; n+=1; print(("PASS " if c else "FAIL ")+a,"" if c else i)
    if not c: sys.exit(1)
def ask(p,jm=False): return ["«"+x+"»" for x in json.loads(p[p.index("["):])]
def conv(d,p,wd):
    os.makedirs(wd,exist_ok=True); return modB_convert.pdf_to_word(p,wd) if d=="p2w" else modB_convert.word_to_pdf(p,wd)
W=tempfile.mkdtemp()
r=filetr.translate_file("s.docx","Italiano",ask,W+"/a"); d=docx.Document(r["files"][0]["path"])
chk("docx text translated", d.paragraphs[0].text=="«Database Systems Report»")
chk("docx heading style kept", d.paragraphs[0].style.name.startswith("Heading"))
chk("docx table translated, numbers untouched", [c.text for c in d.tables[0].rows[1].cells]==["«Ahmed»","95"])
chk("docx header translated", d.sections[0].header.paragraphs[0].text=="«Faculty of Computer Science»")
chk("docx picture kept", len(d.inline_shapes)==1)
chk("docx filename uses language suffix", r["files"][0]["path"].endswith("s_it.docx"))
r=filetr.translate_file("s.docx","عربي",ask,W+"/ar"); d=docx.Document(r["files"][0]["path"])
chk("Arabic target sets right-to-left on paragraphs", "w:bidi" in d.paragraphs[1]._p.xml)
r=filetr.translate_file("s.pptx","English",ask,W+"/p"); p=Presentation(r["files"][0]["path"])
chk("pptx title + bullets + notes", p.slides[0].shapes.title.text=="«Introduction to SQL»" and p.slides[0].notes_slide.notes_text_frame.text=="«Speaker notes here»" and len(p.slides)==2)
r=filetr.translate_file("s.xlsx","English",ask,W+"/x"); w=openpyxl.load_workbook(r["files"][0]["path"])
chk("xlsx text translated, numbers and formulas intact", w["Grades"]["A1"].value=="«Student»" and w["Grades"]["B2"].value==90 and w["Grades"]["D2"].value=="=SUM(B2:B3)" and w["Grades"]["C3"].value.startswith("=IF"))
chk("xlsx sheet names unchanged", w.sheetnames==["Grades","Notes"])
r=filetr.translate_file("s.txt","English",ask,W+"/t"); chk("txt line by line", open(r["files"][0]["path"]).read().startswith("«Hello teacher.»\n«The lecture"))
r=filetr.translate_file("sp.pdf","Italiano",ask,W+"/pdf",convert=conv); chk("pdf returns PDF + editable Word", [os.path.splitext(f["path"])[1] for f in r["files"]]==[".pdf",".docx"], r["files"])
chk("pdf text really translated", "«Faculty" in subprocess.run(["pdftotext",r["files"][0]["path"],"-"],capture_output=True,text=True).stdout)
r=filetr.translate_file("s.png","English",ask,W+"/i",ocr=lambda p:"Final exam on Sunday"); chk("image -> translated Word", r["files"][0]["path"].endswith(".docx") and "«Final exam on Sunday»" in docx.Document(r["files"][0]["path"]).paragraphs[0].text)
r=filetr.translate_file("s.png","English",ask,W+"/i2",ocr=lambda p:""); chk("unreadable image: no file, honest", not r["files"])
open("bad.docx","wb").write(b"not a zip"); r=filetr.translate_file("bad.docx","English",ask,W+"/b"); chk("corrupt docx: no crash, no file", not r["files"] and "محدش اتخصم" in r["text"])
open("e.docx","wb").write(b""); r=filetr.translate_file("e.docx","English",ask,W+"/e"); chk("empty file: no crash", not r["files"])
r=filetr.translate_file("a.zip","English",ask,W+"/z"); chk("unsupported type refused", not r["files"])
# batches: wrong-length model answers are repaired by splitting; malformed never lose text
calls=[0]
def flaky(p,jm=False):
    calls[0]+=1; a=json.loads(p[p.index("["):]); return ["«"+x+"»" for x in a][:-1] if len(a)>1 and calls[0]<3 else ["«"+x+"»" for x in a]
r=filetr.translate_file("s.docx","English",flaky,W+"/f"); d=docx.Document(r["files"][0]["path"]); chk("short answers repaired by splitting", d.paragraphs[0].text=="«Database Systems Report»" and d.paragraphs[2].text.startswith("«"))
def garbage(p,jm=False): return "not json"
r=filetr.translate_file("s.docx","English",garbage,W+"/g"); chk("garbage answers: no file (nothing charged)", not r["files"])
print("ALL PASS",n)
