from pathlib import Path
from copy import deepcopy
from docx import Document
from docx.shared import Pt
ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'poc/reports/submission_v3_20261229_from_standardized'
DOC=BASE/'N3.10_HKDN_3.0/01_DOCX'
def append_source_study(output,source,marker):
    d=Document(DOC/output);src=Document(BASE/'internal/source8'/source)
    text=src.tables[1].rows[1].cells[1].text
    if marker in text:
        retained=text[text.index(marker):]
        c=d.tables[1].rows[1].cells[1]
        if retained not in c.text:
            p=c.add_paragraph(retained)
            original=c.paragraphs[0]
            if original._p.pPr is not None:p._p.insert(0,deepcopy(original._p.pPr))
            if original.runs and original.runs[0]._r.rPr is not None:
                p.runs[0]._r.insert(0,deepcopy(original.runs[0]._r.rPr))
    d.save(DOC/output)
append_source_study('D07_Weekly_Report_W05.docx','N3.10_W05_Weekly_Report(1).docx','Nội dung nghiên cứu:')
for p in DOC.glob('D0*.docx'):
    if not p.name.startswith(('D01_','D02_','D03_','D05_','D08_')):continue
    d=Document(p)
    for t in d.tables:
        hs=[c.text for c in t.rows[0].cells]
        if len(hs)==3 and any('Phiên bản' in x or 'Mã / phiên bản' in x for x in hs) and any('Ngày' in x for x in hs):
            if not any(r.cells[0].text=='3.0' for r in t.rows[1:]):
                r=t.add_row()
                for c,s in zip(r.cells,['3.0','29/12/2026','Tổng hợp hoạt động theo xác nhận nhóm và cập nhật minh chứng kỹ thuật đến 28/12; kết quả sau kỳ được ghi theo thời điểm riêng.']):c.text=s
    d.save(p)

# Scientific limits remain; repair only demonstrated awkward text in fresh copies.
for p in DOC.glob('*.docx'):
    d=Document(p)
    for par in d.paragraphs:
        if par.text.startswith('Phạm vi phiên bản 3.0:'):
            par.text='Tài liệu trình bày kế hoạch, thiết kế và kết quả nghiên cứu theo từng mốc. Các sơ đồ W04/W06 thể hiện thiết kế tại thời điểm lập; hiện trạng triển khai đến 28/12/2026 được tổng hợp trong phần cập nhật và D10.'
    d.save(p)
print('18 generated files finished; source packages remain immutable')
