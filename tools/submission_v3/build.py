from pathlib import Path
from copy import deepcopy
import json, re, shutil, hashlib, zipfile
from docx import Document
from docx.shared import Cm, Pt
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'poc/reports/submission_v3_20261228'
OUT=BASE/'N3.10_HKDN_3.0'
DOC=OUT/'01_DOCX'; PDF=OUT/'02_PDF'; EV=OUT/'03_MINH_CHUNG'
for p in [DOC,PDF,EV]:p.mkdir(parents=True,exist_ok=True)
DATE='28/12/2026'
NAMES=['Nguyễn Văn Thanh','Hà Ngọc Hiếu','Nguyễn Văn Tiệp']
ROLES=['Trưởng nhóm, điều phối kỹ thuật và AI/ML','Frontend, nghiệp vụ và QA tích hợp','Backend, dữ liệu và DevOps']
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def font(run,size=12,bold=None):
    run.font.name='Times New Roman';run.font.size=Pt(size)
    if bold is not None:run.bold=bold
    rpr=run._r.get_or_add_rPr();rf=rpr.rFonts
    if rf is not None:
        for k in ['ascii','hAnsi','eastAsia','cs']:rf.set(qn('w:'+k),'Times New Roman')
def para(d,text,style=None):
    p=d.add_paragraph(style=style);font(p.add_run(text));return p
def table(d,heads,rows):
    t=d.add_table(rows=1,cols=len(heads));t.style='Table Grid';t.autofit=True
    for c,s in zip(t.rows[0].cells,heads):c.text=s
    for row in rows:
        for c,s in zip(t.add_row().cells,row):c.text=str(s)
    trpr=t.rows[0]._tr.get_or_add_trPr();trpr.append(OxmlElement('w:tblHeader'))
    for i,row in enumerate(t.rows):
        for c in row.cells:
            for p in c.paragraphs:
                p.paragraph_format.space_after=Pt(3)
                for r in p.runs:font(r,11,i==0)
    return t
def heading(d,s):return para(d,s,'Heading 1')
def new(title,code,period=None):
    d=Document();s=d.sections[0];s.page_width=Cm(21);s.page_height=Cm(29.7)
    s.top_margin=Cm(2);s.bottom_margin=Cm(2);s.left_margin=Cm(2.5);s.right_margin=Cm(2)
    st=d.styles['Normal'];st.font.name='Times New Roman';st.font.size=Pt(12)
    st.paragraph_format.line_spacing=1.08;st.paragraph_format.space_after=Pt(5)
    for nm in ['Heading 1','Heading 2']:
        st=d.styles[nm];st.font.name='Times New Roman';st.font.size=Pt(13);st.font.color.rgb=None
        st.paragraph_format.space_before=Pt(10);st.paragraph_format.space_after=Pt(5)
        st.paragraph_format.keep_with_next=True
    p=para(d,'TRƯỜNG ĐẠI HỌC GIAO THÔNG VẬN TẢI TP. HỒ CHÍ MINH');p.alignment=1
    for r in p.runs:font(r,11,True)
    p=para(d,title,'Title');p.alignment=1
    for r in p.runs:font(r,16,True)
    para(d,f'Nhóm N3.10 · Mã tài liệu {code} · Phiên bản 3.0'.replace(' · ', ' | '))
    if period:para(d,period)
    para(d,'Trưởng nhóm: Nguyễn Văn Thanh. Giảng viên hướng dẫn: Lê Văn Quốc Anh.')
    para(d,'Ngày tổng hợp: '+DATE+'.')
    footer=s.footer.paragraphs[0];footer.alignment=2
    font(footer.add_run('N3.10 - 3.0    '),10)
    fld=OxmlElement('w:fldSimple');fld.set(qn('w:instr'),'PAGE');footer._p.append(fld)
    return d
def save(d,name):
    d.core_properties.author='Nhóm N3.10';d.core_properties.last_modified_by='Nhóm N3.10'
    d.core_properties.comments='';d.save(DOC/(name+'.docx'))
def refs(d,ids):
    para(d,'Minh chứng: '+', '.join(ids)+'. Tra cứu mã tại D09 và thư mục 03_MINH_CHUNG.')

evidence={
'E01':('N3.10_PHIEU_NHIEM_VU_2026-12-12/N3.10_17_Cau_Tra_Loi_Da_Chot_2026-12-13.md','Xác nhận thông tin, vai trò và hoạt động W01-W06 ngày 13/12'),
'E02':('poc/reports/schedule/PRIOR_WEEKS_REVIEW_20261227.md','Đối soát lịch, nguồn tài liệu W01-W08'),
'E03':('poc/reports/phase2/ml_bgl_validation.json','Số liệu xác thực BGL, 279 thông điệp'),
'E04':('poc/reports/schedule/UPGRADES_W08_RESULT_20261228.md','Kết quả kỹ thuật bổ sung ngày 28/12'),
'E05':('poc/reports/schedule/upgrades_qa_20261228/ARTIFACT_QA.md','QA độc lập đúng gói ngày 28/12'),
'E06':('poc/reports/schedule/upgrades_qa_20261228/new1/tests.xml','209 ca Python trên gói'),
'E07':('poc/reports/schedule/qa_v2_1227/OPS_QA.md','QA OpenSearch local ngày 27/12'),
'E08':('poc/reports/schedule/UI_LAB_RESULT_20261227.md','Tích hợp UI, phát lại và LAB ngày 27/12'),
'E09':('poc/reports/schedule/W08_PROGRESS_20261227.md','Checklist W08 19/20 với ngày bổ sung riêng'),
'E10':('N3.10_FINAL/03_INTERNAL_QA/FINAL_QUALITY_REPORT.md','Dấu vết rà soát tài liệu trong W07'),
'E11':('poc/reports/schedule/SCHEDULE_AUTHORITY.md','Lịch 18 kỳ và thẩm quyền áp dụng'),
'E12':('poc/dist/n3.10-w08-upgrades-local-20261228.zip','Gói phần mềm local đã được QA, nguồn và manifest'),
'E13':('N3.10_FINAL/03_INTERNAL_QA/DM_FINAL_D07_NUMERIC_REVIEW_01.md','Đối chiếu ví dụ tổng hợp W05'),
'E14':('poc/reports/schedule/upgrades_qa_20261228/new1/independent-journal.xml','23 ca độc lập phục hồi journal'),
'E15':('poc/reports/schedule/upgrades_qa_20261228/source90.json','Định danh 90 tệp nguồn được QA'),
}
provenance=[]
for eid,(src,title) in evidence.items():
    p=ROOT/src
    if not p.is_file():raise FileNotFoundError(p)
    target=EV/(eid+'_'+p.name);shutil.copy2(p,target)
    provenance.append({'id':eid,'title':title,'source':src,'file':target.name,'sha256':sha(p),'bytes':p.stat().st_size})
(EV/'DANH_MUC_NGUON.json').write_text(json.dumps(provenance,ensure_ascii=False,indent=2),encoding='utf-8')

snapshot=[
('Tiếp nhận và khám phá','26 log và 27 metric tổng hợp; API danh sách, chi tiết, phân trang và bằng chứng.','E04, E05'),
('Bộ luật B','53 đầu vào, 52 chấm được, 1 thiếu giá trị, 0 cờ. Bộ đối chứng riêng: 11 đầu vào, 5 cờ (2 log, 3 metric).','E04, E05'),
('OpenSearch local','TLS, ghi/đọc, đối chiếu ID; khởi động lại cùng dữ liệu và giữ nội dung đã được kiểm ngày 27/12.','E07'),
('Phát lại','52 ACK thật và 1 dòng cách ly do thiếu múi giờ; ACK SQLite trên console là phép kiểm riêng.','E04, E05'),
('Giao diện và LAB','HTML/JavaScript/CSS; mẫu log, nhóm đối chứng, 4 cặp LAB có ánh xạ; không ghép tùy tiện nguồn công khai.','E05, E08'),
('Kiểm thử đúng gói','209 ca Python, 22 ca Node; 188 yêu cầu HTTP; 23 ca phục hồi bổ sung. Các lượt chạy lặp không cộng thêm.','E05, E06, E14'),
('Môi trường','Môi trường mới CPython 3.12.13 cài 26 thư viện ngoại tuyến theo hash; phạm vi Windows AMD64.','E05'),
]
def current(d):
    heading(d,'CẬP NHẬT HIỆN TRẠNG NGÀY 28/12/2026')
    para(d,'Các kết quả sau đây bổ sung cho mốc thiết kế và kế hoạch ban đầu. Kết quả ngày 27-28/12 thuộc W09, sau hạn W08 ngày 26/12; không dùng làm bằng chứng hoàn thành đúng hạn W08 hoặc đóng góp cá nhân của sinh viên.')
    table(d,['Thành phần','Kết quả đã kiểm chứng','Nguồn'],snapshot)
    para(d,'W08 đạt 19/20 điều kiện của checklist local tại thời điểm cập nhật, tương đương 95%; đây không phải tỷ lệ hoàn thành toàn dự án hoặc điểm chất lượng. Bộ luật B là rule_only, không phải Isolation Forest. Không có cờ trên bộ registered không chứng minh dữ liệu bình thường hay độ chính xác mô hình.')
    para(d,'Bản xem trước local đạt PASS LIMITED theo QA đúng gói. Phần giao diện mới chưa có kiểm tra trình duyệt 390 px và toàn bộ luồng bàn phím. Cấu hình khởi chạy OpenSearch và bước chuẩn bị CLI vẫn dùng workspace nguồn; gói không phải bộ cài độc lập. Đánh giá cuối giữ nhãn, quyền dữ liệu và nghiệm thu sản xuất nằm ngoài kết quả này.')
    refs(d,['E04','E05','E07','E08','E09'])

def replace_text(el,old,new):
    nodes=el.xpath('.//w:t');text=''.join(n.text or '' for n in nodes)
    while old in text:
        a=text.index(old);b=a+len(old);pos=0;written=False
        for n in nodes:
            s=n.text or '';end=pos+len(s)
            if end>a and pos<b:
                lo=max(0,a-pos);hi=min(len(s),b-pos)
                n.text=s[:lo]+(new if not written else '')+s[hi:];written=True
            pos=end
        text=''.join(n.text or '' for n in nodes)
def allparas(d):return d.element.xpath('.//w:p')
replacements={
'Phiên bản 2.0 — cập nhật 17/12/2026':'Phiên bản 3.0 — cập nhật 28/12/2026',
'Theo thông tin nhóm cung cấp, giảng viên đã duyệt đề tài; chưa có ngày duyệt riêng hoặc xác nhận phê duyệt chi tiết công nghệ.':'Theo xác nhận của nhóm ngày 13/12/2026, giảng viên đã duyệt đề tài. Phạm vi công nghệ chi tiết do nhóm nghiên cứu và lựa chọn.',
'Trách nhiệm theo phương án':'Trách nhiệm được phân công',
'Vai trò theo phương án':'Vai trò được phân công',
'Công việc chính theo phương án':'Công việc theo phân công đã xác nhận',
'Phân công W04 theo phương án':'Phân công W04',
'Phân công W06 theo phương án':'Phân công W06',
'Phân công thể hiện trách nhiệm dự kiến, không xác định ngày hoàn thành từng người.':'Hoạt động thiết kế đã hoàn thành theo xác nhận nhóm ngày 13/12/2026; nguồn xác nhận không phải bảng chấm công.',
'unit positive thật':'đơn vị dương tính thực',
'eligible population':'tập đơn vị đủ điều kiện',
'silently':'âm thầm',
'effort review':'công sức rà soát',
'denominator0':'mẫu số bằng 0',
'Coverage positive thật':'Tỷ lệ dương tính thực được phát hiện',
'Cân bằng harmonic precision/recall':'Trung bình điều hòa Precision và Recall',
'Tổng fraction đúng, dễ hiểu':'Tỷ lệ dự đoán đúng trên toàn bộ mẫu',
'Estimator/ties/positive prevalence ảnh hưởng':'Phụ thuộc cách ước lượng, đồng hạng và tỷ lệ dương tính',
'Không có positive thì N/A':'Không có dương tính thực thì không xác định',
'Tập trung positive khi imbalanced':'Chú trọng lớp dương tính khi dữ liệu lệch lớp',
'không gọi calibrated probability':'không diễn giải là xác suất đã hiệu chuẩn',
'Leakage, nhầm unit, retune test':'Rò rỉ dữ liệu, nhầm đơn vị và điều chỉnh trên tập đánh giá',
'Ba người, custody và availability':'Nguồn lực ba thành viên, quản lý nhãn và lịch phối hợp',
'Source register; quyền/nhãn/schema':'Danh mục nguồn; quyền sử dụng, nhãn và cấu trúc dữ liệu',
'Train-only state và cùng protocol':'Chỉ khớp trạng thái trên tập huấn luyện, cùng đặc tả đánh giá',
'F01 riêng; ngày lập thật; không progress suy diễn':'Tách hoạt động lịch sử với sản phẩm hiện tại; ghi đúng ngày lập và phương pháp tổng hợp tiến độ',
'Quarantine và đối soát nhập; không lộ nhãn; adapter test':'Cách ly dữ liệu lỗi, đối soát nhập, bảo vệ nhãn và kiểm thử bộ chuyển đổi',
'Ngày31/10 không được tự ghép vào W01 hoặc W02':'W01 kết thúc ngày 30/10/2026; W02 bắt đầu ngày 01/11/2026',
}
activity_statement='Hoạt động W01-W06 đã hoàn thành theo xác nhận của nhóm ngày 13/12/2026. Phân công theo vai trò được ghi nhận trong hồ sơ; xác nhận này không phải bằng chứng độc lập về ngày công hoặc nghiệm thu phần mềm. [1]'
old_statement='Trạng thái hoạt động được ghi nhận theo báo cáo của nhóm ngày 13/12/2026, không phải xác nhận độc lập ngày thực hiện, kết quả từng thành viên hoặc nghiệm thu phần mềm. Phân công dưới đây là phương án công việc; không dùng để suy kết quả cá nhân. [1]'
replacements[old_statement]=activity_statement

TECH=[('N3.10_W01_Team_Registration','D01'),('N3.10_W02_Project_Plan','D02'),('N3.10_Project_Management','D03'),('N3.10_W04_Requirements_Data_Baseline','D05'),('N3.10_W06_Analysis_and_System_Design','D08')]
for stem,code in TECH:
    src=ROOT/'N3.10_FINAL/01_FINAL_DOCX'/(stem+'.docx');d=Document(src)
    for p in allparas(d):
        for old,newtext in replacements.items():replace_text(p,old,newtext)
        txt=''.join(p.xpath('.//w:t/text()'))
        if 'ít nhất 80% tổng ca đạt' in txt:
            replace_text(p,'ít nhất 80% tổng ca đạt','điểm cổng chất lượng ít nhất 90/100 dựa trên bằng chứng')
            replace_text(p,'không có lỗi nghiêm trọng cản trình diễn','không có lỗi Critical/High, mọi ca bắt buộc và build đều đạt')
    # Preserve diagrams, equations, styles and section geometry; allow normal flow between headings.
    for st in d.styles:
        if st.type==1 and st.name.startswith('Heading'):
            st.paragraph_format.page_break_before=False
    for p in d.paragraphs:
        if p.style.name.startswith('Heading'):p.paragraph_format.page_break_before=False
    # Current status tables replace obsolete statements, while all design/experiment data remain intact.
    for t in d.tables:
        if len(t.rows)>1 and t.rows[0].cells[0].text in ('Hạng mục','Module'):
            for row in t.rows[1:]:
                cells=row.cells;key=cells[0].text
                if key in ['Storage','Storage live'] and len(cells)>=3:
                    cells[1].text='OpenSearch local: TLS, ghi/đọc và khởi động lại đã kiểm 27/12 [V3].'
                    cells[2].text='Fixture local; không phải triển khai sản xuất hoặc kiểm tải doanh nghiệp.'
        if len(t.rows)>1 and t.rows[0].cells[0].text=='Mã' and 'Bằng chứng còn thiếu' in t.rows[0].cells[1].text:
            for row in t.rows[1:]:
                if row.cells[0].text=='Tích hợp kho lưu trữ':
                    row.cells[1].text='OpenSearch local đã kiểm 27/12';row.cells[2].text='TLS/ghi/đọc/khởi động lại đạt giới hạn fixture; chi tiết [V3].'
                if row.cells[0].text=='Tái lập môi trường sạch':
                    row.cells[1].text='Môi trường sạch theo hash đã kiểm 27-28/12';row.cells[2].text='26 thư viện; đúng gói Windows/CPython 3.12.13. Không chứng minh mọi môi trường.'
    if code=='D03':
        t=d.tables[7]
        for c,s in zip(t.rows[0].cells,['WBS','Hạn kế hoạch','Trạng thái đến 28/12','Căn cứ hiện trạng','Thời điểm bằng chứng']):c.text=s
        states={'N3-W01':'Đang theo dõi','N3-W02':'Có tài liệu yêu cầu/thiết kế','N3-W03':'Có registry và validation; quyền cuối theo nguồn','N3-W04':'Có thiết kế tách nhãn; chưa đánh giá cuối','N3-W05':'Đã có pipeline local giới hạn','N3-W06':'Có baseline/IF validation và luật B riêng','N3-W07':'Đã tích hợp giao diện local','N3-W08':'API/replay/OpenSearch local đã kiểm','N3-W09':'QA local theo từng gói','N3-W10':'Theo lịch W13','N3-W11':'Theo lịch W16','N3-W12':'Theo lịch W16','N3-W13':'Có bộ hồ sơ và demo local','N3-W14':'Theo lịch W17-W18'}
        for row in t.rows[1:]:
            key=row.cells[0].text;row.cells[2].text=states.get(key,'Theo kế hoạch')
            row.cells[3].text='D01-D08; E01-E05' if key in list(states)[:9] else 'Lịch D02/D03; E11'
            row.cells[4].text='Xác nhận 13/12; cập nhật kỹ thuật 27-28/12' if key in list(states)[:9] else 'Kỳ kế hoạch, không phải ngày thực hiện'
        t=d.tables[11]
        for c,s in zip(t.rows[0].cells,['Mã mốc','Kỳ','Mốc nguồn','Trạng thái hồ sơ','Sản phẩm hiện có']):c.text=s
        for row in t.rows[1:]:
            w=row.cells[1].text
            row.cells[2].text='Xác nhận 13/12/2026' if w in ['W01','W02','W03','W04','W05','W06'] else 'Cập nhật 28/12/2026'
            row.cells[3].text='Có tài liệu; hoạt động được nhóm xác nhận' if w in ['W01','W02','W03','W04','W05','W06'] else ('Có kết quả local; xem ngày bổ sung riêng' if w in ['W07','W08'] else 'Theo lịch')
            row.cells[4].text={'W01':'D01','W02':'D02, D03, báo cáo W02','W03':'D04','W04':'D05, M01, báo cáo W04','W05':'D07','W06':'D08, báo cáo W06','W07':'Báo cáo W07, E10','W08':'Báo cáo W08, M02, D10'}.get(w,'Đầu ra theo lịch D02')
        t=d.tables[44]
        for row in t.rows[1:]:
            w=row.cells[0].text
            if w=='W07':row.cells[2].text='Có dấu vết rà soát tài liệu 17-19/12 (E10)'
            elif w=='W08':row.cells[2].text='Có prototype local; 19/20 tại snapshot 28/12, gồm bổ sung sau hạn (E09)'
            elif w not in ['W01','W02','W03','W04','W05','W06']:row.cells[2].text='Theo kế hoạch'
    # Make the old design snapshot explicit before its main body.
    first=next((p for p in d.paragraphs if p.style.name=='Heading 1' and p.text not in ['MỤC LỤC']),None)
    if first:
        note=first.insert_paragraph_before('Phạm vi phiên bản 3.0: giữ nội dung kế hoạch, thiết kế và số liệu gốc; kết quả triển khai bổ sung được tổng hợp tại mục CẬP NHẬT HIỆN TRẠNG và D10. Những sơ đồ tại mốc W04/W06 thể hiện thiết kế tại thời điểm lập; bảng cập nhật ngày 28/12 là căn cứ hiện trạng mới nhất.')
        for r in note.runs:font(r,11)
    current(d)
    para(d,'[V3] N3.10. Báo cáo kết quả prototype và danh mục minh chứng phiên bản 3.0, D09-D10, ngày 28/12/2026. Các tệp nguồn E01-E15 kèm theo bộ hồ sơ.')
    if code=='D01':
        # Registration is a short administrative record, without a separate cover.
        pars=list(d.paragraphs)
        for p in pars[:13]:
            if p._p.getparent() is not None:p._p.getparent().remove(p._p)
        d.paragraphs[0].insert_paragraph_before('D01 - ĐĂNG KÝ ĐỀ TÀI VÀ THÀNH LẬP NHÓM - N3.10 - 3.0','Title')
    save(d,code+'_'+stem.replace('N3.10_',''))

tasks={
1:['Tổng hợp thông tin thành viên, tìm hiểu mục tiêu đề tài.','Đọc đề tài, xác định chức năng cơ bản.','Tìm hiểu tổng quan yêu cầu kỹ thuật.'],
2:['Xây dựng kế hoạch dự án, tìm hiểu phương pháp ML.','Tìm hiểu nghiệp vụ và chức năng giao diện.','Khảo sát công nghệ Backend và lưu trữ.'],
3:['Tìm hiểu log, metric và Isolation Forest.','Khảo sát yêu cầu người dùng và chức năng chính.','Tìm hiểu cấu trúc và phương án thu thập dữ liệu.'],
4:['Khảo sát dữ liệu mẫu, nghiên cứu phương án baseline.','Tổng hợp yêu cầu chức năng và phác thảo giao diện.','Kiểm tra dữ liệu mẫu, đề xuất schema sơ bộ.'],
5:['Nghiên cứu quy trình training và validation Isolation Forest.','Phác thảo giao diện danh sách và chi tiết cảnh báo.','Tìm hiểu OpenSearch và phương án API dữ liệu.'],
6:['Thiết kế luồng xử lý dữ liệu và mô hình AI/ML.','Thiết kế giao diện và luồng tương tác.','Thiết kế kiến trúc Backend, lưu trữ và API.']}
periods=['26-30/10/2026','01-14/11/2026','15-21/11/2026','22-28/11/2026','29/11-05/12/2026','06-12/12/2026','13-19/12/2026','20-26/12/2026']
goals=['Đăng ký và thành lập nhóm.','Thống nhất vai trò, phạm vi và kế hoạch triển khai.','Khảo sát sơ bộ nghiệp vụ, dữ liệu và phương pháp phát hiện.','Phân tích yêu cầu, khảo sát dữ liệu và nghiên cứu baseline.','Nghiên cứu kỹ thuật và phương án tích hợp.','Hoàn thành tài liệu phân tích và thiết kế giải pháp.','Rà soát tài liệu và chuẩn bị triển khai prototype.','Xây dựng, tích hợp và kiểm thử prototype local; tổng hợp báo cáo tháng 02.']
outputs=['D01: thông tin nhóm, đề tài, MSSV và vai trò.','D02/D03: kế hoạch 18 kỳ, 14 gói WBS và ma trận trách nhiệm.','D04: tổng hợp khảo sát sơ bộ.','D05 và M01: yêu cầu, dữ liệu, phương pháp baseline và tổng hợp tháng.','D07: tiến độ nghiên cứu kỹ thuật; ví dụ tổng hợp log/metric có dấu vết ngày 29/11.','D08: luồng dữ liệu, kiến trúc, API, giao diện, bảo mật và thiết kế kiểm thử.','Hồ sơ rà soát tài liệu có nhật ký sửa 17/12, tái kiểm 18/12 và báo cáo QA 19/12 (E10).','Trong kỳ có phát triển explorer hai luồng, luật B được chọn ngày 24/12 và kiểm thử local. Checklist tổng hợp sau kỳ ghi 19/20; các kiểm OpenSearch, môi trường sạch và tích hợp mới ngày 27-28/12 được tách tại D10.']
weekly_titles=['1. Mục tiêu tuần','2. Công việc hoàn thành','3. Tiến độ dự án và minh chứng','4. Hoạt động thực tế và Coursera','5. Việc chưa hoàn thành và lý do','6. Rủi ro, đề xuất xử lý','7. Kế hoạch tuần sau']
for w in range(1,9):
    code={3:'D04',5:'D07'}.get(w,'W'+str(w).zfill(2))
    d=new('WEEKLY REPORT - BÁO CÁO TUẦN W'+str(w).zfill(2),code,'Kỳ báo cáo: '+periods[w-1])
    heading(d,weekly_titles[0]);para(d,goals[w-1])
    heading(d,weekly_titles[1])
    if w<=6:
        table(d,['Thành viên','Công việc được nhóm xác nhận hoàn thành'],list(zip(NAMES,tasks[w])))
        para(d,'Căn cứ xác nhận hoạt động: nhóm chốt ngày 13/12/2026 (E01). Báo cáo được tổng hợp hồi cứu ngày 28/12/2026; không dùng làm bảng chấm công hoặc xác nhận ngày thực hiện từng người.')
    else:
        para(d,outputs[w-1])
        table(d,['Đầu mối theo vai trò','Phạm vi phụ trách'],list(zip(NAMES,ROLES)))
        para(d,'Đầu mối trên là phân công quản lý. Kết quả kỹ thuật và rà soát tự động được ghi theo hồ sơ thực thi, không quy thành thành tích cá nhân khi chưa có xác nhận tương ứng.')
    heading(d,weekly_titles[2]);para(d,outputs[w-1] if w<=6 else ('E10 ghi nhận công việc tài liệu trong kỳ.' if w==7 else 'Luật B: 53 đầu vào, 52 chấm được, một thiếu giá trị và không có cờ trên registered. Controls riêng có 5 cờ. Quy tắc này không phải Isolation Forest và không đo độ chính xác. E09 mô tả checklist với các ngày hoàn thành khác nhau.'))
    refs(d,['E01','E02'] if w<=6 else (['E02','E10'] if w==7 else ['E04','E05','E09']))
    heading(d,weekly_titles[3]);para(d,'Hoạt động chuyên môn trong kỳ được trình bày tại mục 2-3. Báo cáo không xác nhận tỷ lệ hoàn thành hoặc chứng chỉ Coursera.')
    heading(d,weekly_titles[4])
    para(d,('Phạm vi tuần là nghiên cứu và thiết kế; nghiệm thu tích hợp và đánh giá cuối thuộc các mốc tiếp theo.' if w not in [4,7,8] else 'Baseline thực nghiệm được trình bày ở D05 là kết quả bổ sung sau W04.' if w==4 else 'Dấu vết QA tài liệu trong kỳ không xác nhận prototype đã hoàn thành hoặc được nghiệm thu tại W07.' if w==7 else 'C20 còn ở trạng thái một phần trong checklist local. Kết quả 27-28/12 là bổ sung sau hạn, không được tính là đạt trước 26/12.'))
    heading(d,weekly_titles[5]);para(d,'Tách log và metric, giữ nguồn gốc dữ liệu và phân biệt nghiên cứu với nghiệm thu. Không suy cảnh báo thành sự cố hoặc nguyên nhân đã xác nhận. Chỉ dùng dữ liệu nội bộ khi được phép.')
    heading(d,weekly_titles[6]);para(d,goals[w] if w<8 else 'W09: tổng hợp hồ sơ giữa kỳ, trình diễn prototype local và chuẩn bị đánh giá chéo; tiếp tục theo lịch W10-W18.')
    save(d,f'{code}_Weekly_Report_W{w:02d}')

for month in [1,2]:
    d=new(f'MONTHLY REPORT - BÁO CÁO THÁNG {month:02d}',f'M{month:02d}',('Kỳ tổng hợp W01-W04: 26/10-28/11/2026' if month==1 else 'Kỳ tổng hợp W05-W08: 29/11-26/12/2026'))
    for idx,title in enumerate(['Mục tiêu tháng','Kết quả chính','Các mốc và sản phẩm dự án','Tiến độ Coursera từng Member','Đánh giá đóng góp thành viên','Vấn đề tồn đọng','Kế hoạch tháng tiếp theo'],1):
        heading(d,f'{idx}. {title}')
        if idx==1:para(d,'Khởi động, lập kế hoạch, khảo sát yêu cầu và dữ liệu; nghiên cứu baseline.' if month==1 else 'Thiết kế giải pháp, phát triển và kiểm thử prototype hai luồng log/metric trong môi trường local.')
        if idx==2:
            for w in (range(1,5) if month==1 else range(5,9)):para(d,f'W{w:02d}: '+outputs[w-1])
            if month==2:para(d,'Kết quả ngày 27-28/12 được trình bày riêng ở D10. Báo cáo tháng 02 là kỳ tổng hợp theo lịch trên; M08/C20 là ký hiệu mốc và checklist nội bộ, không phải số thứ tự báo cáo tháng.')
        if idx==3:table(d,['Kỳ','Đầu ra'],[(f'W{w:02d}',outputs[w-1]) for w in (range(1,5) if month==1 else range(5,9))])
        if idx==4:table(d,['Thành viên','Nội dung ghi nhận'],[(n,'Không công bố tỷ lệ hoặc chứng chỉ Coursera trong kỳ tổng hợp này.') for n in NAMES])
        if idx==5:
            table(d,['Thành viên','Đóng góp theo xác nhận nhóm ngày 13/12'],[(NAMES[i],'; '.join(tasks[w][i] for w in (range(1,5) if month==1 else range(5,7)))) for i in range(3)])
            if month==2:para(d,'Phần trên ghi hoạt động W05-W06 đã được nhóm xác nhận. Kết quả công cụ hỗ trợ tại W07-W08 được báo theo phiên thực thi, không bổ sung điểm hay tỷ trọng đóng góp cho từng thành viên.')
        if idx==6:para(d,'Các kết quả công khai và tổng hợp chỉ dùng cho nghiên cứu local. Kết quả BGL không thay đánh giá cuối; quyền nhãn và quy trình đánh giá cuối được giữ theo kế hoạch.' if month==1 else 'Prototype được chấp nhận trong phạm vi local giới hạn theo QA từng gói. Checklist không tương đương nghiệm thu toàn dự án; kiểm trình duyệt mới và đánh giá cuối chưa nằm trong kết quả đã xác nhận.')
        if idx==7:para(d,'W05-W08: nghiên cứu kỹ thuật, thiết kế, xây dựng và tích hợp prototype.' if month==1 else 'W09 đánh giá giữa kỳ; W10-W12 hoàn thiện chức năng chính; W13 kiểm điều kiện và đóng băng phiên bản theo kế hoạch.')
    refs(d,['E01','E02','E03'] if month==1 else ['E01','E02','E04','E05','E09','E11'])
    save(d,('D06_' if month==1 else '')+f'Monthly_Report_M{month:02d}')

d=new('BÁO CÁO PROTOTYPE VÀ KIỂM THỬ LOCAL','D10','Mốc W08 và kết quả bổ sung W09 ngày 27-28/12/2026')
heading(d,'1. Kết quả và phạm vi');para(d,'Nguyên mẫu có luồng tiếp nhận, chuẩn hóa, phát hiện bằng luật B, lưu trữ OpenSearch, API và giao diện khám phá. Bản phần mềm ngày 28/12 có QA độc lập nguồn và đúng gói đạt PASS LIMITED local. Kết quả thuộc dữ liệu tổng hợp local; không là nghiệm thu hệ thống VNPT hoặc mô hình học máy cuối.')
current(d)
heading(d,'2. Định danh gói và khả năng chạy lại')
para(d,'Gói E12: n3.10-w08-upgrades-local-20261228.zip. SHA-256: '+sha(ROOT/evidence['E12'][0])+'. Gói gồm 91 thành viên: 90 tệp nguồn và manifest. Mã nguồn sản phẩm được QA ở commit 6d0d362329becadb9240a62351301e47eb1a02e3. Tệp E15 ghi nguồn đã duyệt.')
para(d,'Giải nén gói vào thư mục dự án local mới và đọc poc/deployment/w08/PIPELINE_RUNBOOK.md trong gói. Tái tạo môi trường theo khóa phụ thuộc và kho wheel được vận hành cung cấp. Gói không chứa OpenSearch/JVM, credential, tệp CA hoặc kho wheel. Không đặt thông tin xác thực vào báo cáo. Chế độ launcher một lệnh cần workspace nguồn đã được cấu hình; không coi launcher là bộ cài độc lập.')
heading(d,'3. Các phép đối soát độc lập')
table(d,['Phép kiểm','Kết quả','Giới hạn'],[
('Detector B','53 = 52 chấm được + 1 thiếu giá trị; 0 cờ','Không phải kiểm độ chính xác IF'),
('Replay live','53 = 52 ACK + 1 cách ly múi giờ','Dòng cách ly khác ID với dòng thiếu giá trị'),
('Controls','11 đầu vào; 5 cờ, gồm 2 log và 3 metric','Bộ đối chứng tách registered'),
('LAB','4 cặp với 8 tham chiếu bản ghi cùng run','Chỉ ánh xạ PUBLIC_SYNTHETIC đã đăng ký'),
('Outage','11 API phụ thuộc trả 503; 8 API độc lập trả 200','Không lấy dữ liệu tệp thay registered khi kho lỗi'),
('Dừng ứng dụng','SIGINT thoát 0 sau 1,891 giây trong lượt QA','Không suy thành mọi trường hợp shutdown'),
('Phục hồi','23 ca QA journal/crash đạt','Ba child crash dùng SQLite thật, mô phỏng phản hồi mạng; không cưỡng bức crash OpenSearch')])
heading(d,'4. Kết quả ML được giữ nguyên')
table(d,['Phương pháp BGL','TP / FP / TN / FN','Precision / Recall / F1 / AP'],[['Baseline','5 / 8 / 264 / 2','0,384615 / 0,714286 / 0,500000 / 0,470958'],['Isolation Forest','5 / 9 / 263 / 2','0,357143 / 0,714286 / 0,476190 / 0,738382']])
para(d,'Nguồn E03: tập xác thực BGL gồm 279 thông điệp. F1 của IF thấp hơn baseline ở ngưỡng đã chọn; AP cao hơn không thay kết luận này. AP được dẫn từ báo cáo nguồn, không tái tính từ nhãn cuối. IF dùng >; luật tổng hợp dùng >=; baseline public-real dùng > theo hợp đồng riêng. Thành phần kết hợp được nhận diện riêng; canonical_complete=false.')
heading(d,'5. Phân công phụ trách sản phẩm')
table(d,['Thành viên','Phần phụ trách'],list(zip(NAMES,ROLES)))
para(d,'Các báo cáo thực thi E04-E08 ghi hoạt động của công cụ và người kiểm theo từng phiên. Phân công phụ trách không xác nhận tác giả từng dòng mã, ngày công hoặc đóng góp cá nhân W07-W08.')
heading(d,'6. Tài liệu minh chứng');refs(d,['E03','E04','E05','E06','E07','E08','E09','E12','E14','E15'])
save(d,'D10_Prototype_Kiem_thu_va_Ban_giao_Local')

d=new('PHÂN CÔNG VÀ TỔNG HỢP HOẠT ĐỘNG','D11','W01-W08 và trách nhiệm theo vai trò')
table(d,['Thành viên / MSSV','Vai trò'],[(NAMES[i]+' / '+['086205005888','064205014945','054205000342'][i],ROLES[i]) for i in range(3)])
for w in range(1,7):
    heading(d,f'W{w:02d} - '+periods[w-1]);table(d,['Thành viên','Công việc hoàn thành theo xác nhận 13/12'],list(zip(NAMES,tasks[w])))
heading(d,'W07-W08 và đầu mối sản phẩm');para(d,'Hồ sơ ghi nhận rà soát tài liệu W07 và triển khai prototype W08; các kết quả kiểm thử bổ sung 27-28/12 được tổng hợp ở D10. Thanh phụ trách điều phối/ML; Hiếu phụ trách Frontend và QA tích hợp; Tiệp phụ trách Backend/DevOps. Không phân bổ giờ, điểm hoặc tỷ trọng đóng góp từ nhật ký tự động.')
refs(d,['E01','E02','E04','E05']);save(d,'D11_Phan_cong_va_Hoat_dong_Thanh_Hieu_Tiep')

d=new('HỒ SƠ DỰ ÁN N3.10 - PHIÊN BẢN 3.0','D09','Tổng hợp đến hết W08; cập nhật bằng chứng ngày 28/12/2026')
heading(d,'1. Kết quả tổng hợp');para(d,'Đề tài: Phát hiện bất thường trong log và dữ liệu vận hành mạng. Bộ hồ sơ gồm tài liệu đăng ký, kế hoạch/quản lý, yêu cầu và baseline, phân tích thiết kế, báo cáo W01-W08, báo cáo tháng 01-02, phân công và báo cáo prototype. W01-W06 hoàn thành hoạt động theo xác nhận nhóm ngày 13/12; W07 có dấu vết rà soát tài liệu; W08 có kết quả prototype local. Các bổ sung kỹ thuật ngày 27-28/12 được ghi riêng ở D10.')
heading(d,'2. Thành viên và trách nhiệm');table(d,['Thành viên','Vai trò'],list(zip(NAMES,ROLES)))
heading(d,'3. Danh mục tài liệu')
table(d,['Mã','Nội dung'],[['D01','Đăng ký đề tài và thành lập nhóm'],['D02','Kế hoạch dự án'],['D03','Quản lý dự án, WBS, RACI, lịch và rủi ro'],['D04 / D07','Báo cáo tuần W03 / W05'],['W01 / W02 / W04 / W06 / W07 / W08','Các báo cáo tuần còn lại, đủ 8 kỳ'],['D05','Yêu cầu, dữ liệu và baseline'],['D06 / M02','Báo cáo tháng 01 / 02'],['D08','Phân tích và thiết kế hệ thống'],['D09','Tổng hợp và danh mục nguồn'],['D10','Prototype, kiểm thử và bàn giao local'],['D11','Phân công và hoạt động theo thành viên']])
heading(d,'4. Kết quả thực nghiệm và triển khai');para(d,'BGL validation: baseline F1=0,500000; IF F1=0,476190 trên 279 thông điệp. Prototype B là bộ luật riêng trên 53 bản ghi tổng hợp, không dùng kết quả này để tuyên bố IF phát hiện tốt. QA gói ngày 28/12 đạt 209 ca Python, 22 ca Node và 188 yêu cầu HTTP trong phạm vi local; chi tiết định danh, cách chạy và giới hạn ở D10.')
heading(d,'5. Cách đọc hồ sơ và bằng chứng');para(d,'Thư mục 01_DOCX chứa bản chỉnh sửa được, 02_PDF chứa bản kết xuất tương ứng và 03_MINH_CHUNG chứa nguồn được dẫn. Mã E01-E15 xác định chính xác tài liệu và gói phần mềm, kèm kích thước và SHA-256 trong DANH_MUC_NGUON.json. Nguồn minh chứng lịch sử được giữ nguyên nội dung; kết luận của chúng chỉ áp dụng đúng phiên bản và thời điểm ghi trong nguồn.')
table(d,['Mã','Nguồn kèm bộ hồ sơ'],[(x['id'],x['title']+'; '+x['file']) for x in provenance])
heading(d,'6. Phạm vi bàn giao');para(d,'Bộ hồ sơ phục vụ báo cáo học phần và trình diễn nghiên cứu local. Các tài liệu kế hoạch tiếp tục thể hiện mục tiêu tương lai; bản này không tạo chữ ký, đánh giá chéo hoặc xác nhận nghiệm thu thay giảng viên. Nguồn dữ liệu công khai, dữ liệu tổng hợp và dữ liệu nội bộ được phép luôn tách biệt. Nhãn đánh giá cuối và dữ liệu thô công khai không nằm trong gói bàn giao.')
save(d,'D09_Ho_so_N3.10_Phien_ban_3.0')

# Evidence for existing illustrations is retained in the technical DOCX packages.
(OUT/'HUONG_DAN.txt').write_text('N3.10 - Hồ sơ 3.0\nĐọc D09 để tra danh mục. DOCX và PDF cùng tên nằm trong 01_DOCX/02_PDF.\n03_MINH_CHUNG giữ các nguồn trích dẫn và gói phần mềm local đã QA.\nBáo cáo W07/W08 và tháng 02 là báo cáo tổng hợp lập ngày 28/12/2026, không phải chứng từ đã nộp hay phê duyệt trong quá khứ.\nKhông chứa nhãn đánh giá cuối, dữ liệu thô public hoặc thông tin xác thực.\n',encoding='utf-8')
print(json.dumps({'docx':len(list(DOC.glob('*.docx'))),'out':str(OUT),'evidence':len(provenance)},ensure_ascii=False))
