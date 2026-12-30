from pathlib import Path
from docx import Document
from docx.shared import Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
ROOT=Path(__file__).resolve().parents[3]
F=ROOT/'poc/reports/submission_v3_20261228/N3.10_HKDN_3.0/01_DOCX'
def widths(t,values):
    t.autofit=False
    for col,w in zip(t.columns,values):col.width=Cm(w)
    for row in t.rows:
        for c,w in zip(row.cells,values):c.width=Cm(w)
for p in F.glob('D0*.docx'):
    if not p.name.startswith(('D01_','D02_','D03_')):continue
    d=Document(p)
    for t in d.tables:
        for row in t.rows:
            for c in row.cells:
                for par in c.paragraphs:
                    par.alignment=WD_ALIGN_PARAGRAPH.LEFT
                    par.paragraph_format.first_line_indent=Cm(0)
                    par.paragraph_format.left_indent=Cm(0)
                    par.paragraph_format.right_indent=Cm(0)
        if len(t.rows[0].cells)==3 and t.rows[0].cells[1].text=='MSSV':widths(t,[3,3.3,9.7])
    if p.name.startswith('D01_'):
        for par in list(d.paragraphs):
            if par.text.startswith(('Tài liệu trình bày kế hoạch, thiết kế','Phiên bản 3.0 cập nhật thông tin và trách nhiệm')):par._p.getparent().remove(par._p)
    if p.name.startswith('D02_'):
        for par in list(d.paragraphs):
            if par.text.startswith(('Minh chứng: E04, E05, E07','[V3] N3.10. Báo cáo')):par._p.getparent().remove(par._p)
    if p.name.startswith('D03_'):
        widths(d.tables[7],[2,2.7,4.5,3,3.8])
        widths(d.tables[11],[3,1.8,3.2,4,4])
    d.save(p);print(p.name)
