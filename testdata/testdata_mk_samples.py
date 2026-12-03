import docx, openpyxl
from pptx import Presentation
from pptx.util import Inches
from PIL import Image, ImageDraw
d=docx.Document(); d.add_heading("Database Systems Report",1)
p=d.add_paragraph("This is "); r=p.add_run("very important"); r.bold=True; p.add_run(" for the exam.")
d.add_paragraph("Normalization reduces redundancy in tables.")
t=d.add_table(rows=2,cols=2); t.style="Table Grid"
for i,row in enumerate([["Name","Grade"],["Ahmed","95"]]):
    for j,v in enumerate(row): t.cell(i,j).text=v
d.sections[0].header.paragraphs[0].text="Faculty of Computer Science"
Image.new("RGB",(200,100),"orange").save("pic.png"); d.add_picture("pic.png",width=docx.shared.Inches(1.5))
for i in range(60): d.add_paragraph(f"Paragraph number {i} talks about indexes and queries in a relational database system.")
d.save("s.docx")
pr=Presentation(); s=pr.slides.add_slide(pr.slide_layouts[1]); s.shapes.title.text="Introduction to SQL"; s.placeholders[1].text="SELECT statements\nJoins and keys"
s.notes_slide.notes_text_frame.text="Speaker notes here"
pr.slides.add_slide(pr.slide_layouts[5]).shapes.title.text="Summary slide"; pr.save("s.pptx")
wb=openpyxl.Workbook(); ws=wb.active; ws.title="Grades"; ws.append(["Student","Score","Status"]); ws.append(["Ahmed",90,"Passed"]); ws.append(["Sara",70,"=IF(B3>60,\"ok\",\"no\")"]); ws["D1"]="Total"; ws["D2"]="=SUM(B2:B3)"; wb.create_sheet("Notes")["A1"]="Hello world"; wb.save("s.xlsx")
open("s.txt","w").write("Hello teacher.\nThe lecture starts at 9.\n")
im=Image.new("RGB",(500,120),"white"); ImageDraw.Draw(im).text((10,40),"Final exam on Sunday",fill="black"); im.save("s.png")
