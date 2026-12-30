"""Version 3.0 from the eight explicitly confirmed STANDARDIZED root documents.

Reuses tested editing helpers and grounded data, never the old eight output DOCX.
All source documents/guides are immutable and pinned before editing.
"""
from pathlib import Path
from copy import deepcopy
import ast, json, hashlib, shutil, re, zipfile
from docx import Document
from docx.shared import Cm,Pt
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.enum.text import WD_ALIGN_PARAGRAPH

ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'poc/reports/submission_v3_20261229_from_standardized'
OUT=BASE/'N3.10_HKDN_3.0'
DOC=OUT/'01_DOCX';PDF=OUT/'02_PDF';EV=OUT/'03_MINH_CHUNG';QA=OUT/'04_INTERNAL_QA'
for p in [DOC,PDF,EV,QA,BASE/'internal/source8',BASE/'internal/guides']:p.mkdir(parents=True,exist_ok=True)
DATE='29/12/2026'
SOURCE_ROOT=Path('C:/Users/thnh2k5/Downloads/VNPT1.2_STANDARDIZED')
assert SOURCE_ROOT.is_dir()
baseline=json.loads((BASE/'internal/source8_manifest.json').read_text(encoding='utf-8'))
guides=json.loads((BASE/'internal/guide_manifest.json').read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
assert len(baseline)==8
for row in baseline+guides:
    p=Path(row['path']);assert sha(p)==row['sha256'],p
    shutil.copy2(p,BASE/'internal'/('source8' if row in baseline else 'guides')/p.name)
(QA/'SOURCE_PROVENANCE.json').write_text(json.dumps({'confirmed_source_root':str(SOURCE_ROOT),'source8':baseline,'guides':guides,'compiled_on':DATE,'authority':'Explicit confirmed path; no use of history/ZIP_READBACK or N3.10_FINAL as document input'},ensure_ascii=False,indent=2),encoding='utf-8')

# Load only definitions/literal data from earlier task script. No old build is executed.
oldtree=ast.parse((ROOT/'poc/tools/submission_v3/build.py').read_text(encoding='utf-8'))
defs={'font','para','table','heading','new','save','refs','current','replace_text','allparas'}
data={'NAMES','ROLES','snapshot','replacements','tasks','periods','goals','outputs','weekly_titles','evidence','TECH'}
for node in oldtree.body:
    if isinstance(node,ast.FunctionDef) and node.name in defs:
        exec(compile(ast.Module(body=[node],type_ignores=[]),'<reused-helper>','exec'),globals())
    elif isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name) and node.targets[0].id in data:
        globals()[node.targets[0].id]=ast.literal_eval(node.value)

replacements.update({
 'Phiên bản 2.1':'Phiên bản 3.0 — cập nhật '+DATE,
 'Theo thông tin nhóm cho':'Theo xác nhận của nhóm ngày 13/12/2026',
 'Đặc tả thiết kế, mã nguồn, kết quả kiểm thử và nghiệm thu phân biệt':'Tài liệu phân biệt đặc tả thiết kế, mã nguồn, kết quả kiểm thử và nghiệm thu',
 'chủ dự án cho':'chủ dự án cung cấp',
 'nào được cho':'nào được cung cấp',
 'lọc theo điều kiện được giúp':'lọc theo điều kiện được hỗ trợ',
 'nguồn/định dạng được giúp':'nguồn và định dạng được hỗ trợ',
 '→ cho file/API':'→ cung cấp tệp hoặc dữ liệu qua API',
 'mức và.':'mức đồng thời.',
 'không áp dụng và cả hai hệ số':'không áp dụng đồng thời cả hai hệ số',
 'Bộ tiếp nhận hiện có giúp CSV và JSONL':'Bộ tiếp nhận hiện có hỗ trợ CSV và JSONL',
 'Mã nguồn hiện có cho tiếp nhận tệp':'Mã nguồn hiện có hỗ trợ tiếp nhận tệp',
 'những chức năng chưa có phân biệt':'các chức năng mục tiêu được phân biệt',
 'Payload item đầy đủ phải và tuân':'Đối tượng kết quả đầy đủ phải đồng thời tuân thủ',
 'Hai chế độ không cho route nhãn':'Hai chế độ không cung cấp tuyến truy cập nhãn',
 'Nguyên mẫu hiện có mới giúp từng phần':'Nguyên mẫu hiện có triển khai từng phần',
 'Ingestion parser normalization hai luồng':'Tiếp nhận, phân tích và chuẩn hóa hai luồng',
 'Features rules baseline IF validation':'Đặc trưng, luật, baseline và xác thực Isolation Forest',
 'Audit nguồn và protocol':'Rà soát nguồn và đặc tả đánh giá',
 'Đường dẫn tính từ thư mục gốc của kho mã dự án.':'Các đường dẫn mã nguồn tính từ thư mục dự án; mã nguồn phần mềm và các nguồn bổ sung được tra cứu qua danh mục minh chứng E01-E18.',
 'URL kho mã: __________.':'',
})
for word in ['Trạng thái hoạt động ghi nhận theo báo cáo của nhóm ngày 13/12/2026, không phải xác nhận độc lập ngày thực hiện, kết quả từng thành viên hoặc nghiệm thu phần mềm. Phân công dưới đây là phương án công việc; không dùng để suy kết quả cá nhân. [1]']:
    replacements[word]='Hoạt động tinh gọn W01-W06 hoàn thành theo xác nhận của nhóm ngày 13/12/2026. Phân công theo vai trò được ghi nhận cùng nguồn xác nhận; đây không phải bảng ngày công hoặc nghiệm thu phần mềm. [1]'

source_by_code={}
for stem,code in TECH:
    name=stem+('' if code=='D03' else '(1)')+'.docx'
    source_by_code[code]=BASE/'internal/source8'/name
    assert source_by_code[code].is_file()
SOURCES=source_by_code

# Apply the already reviewed scoped edits to fresh copies of the correct five sources.
techloop=deepcopy(next(n for n in oldtree.body if isinstance(n,ast.For) and ast.unparse(n.target)=='(stem, code)'))
newbody=[]
for n in techloop.body:
    if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='src' for t in n.targets):
        n.value=ast.parse('SOURCES[code]',mode='eval').body
    if isinstance(n,ast.If) and ast.unparse(n.test)=="code == 'D01'":continue
    if isinstance(n,ast.Expr) and isinstance(n.value,ast.Call) and isinstance(n.value.func,ast.Name) and n.value.func.id=='current':continue
    newbody.append(n)
techloop.body=newbody;ast.fix_missing_locations(techloop)
exec(compile(ast.Module(body=[techloop],type_ignores=[]),'<source2.2-scoped-edits>','exec'),globals())

# Finish text fixes using only the generated correct-source copies.
fixtree=ast.parse((ROOT/'poc/tools/submission_v3/fix.py').read_text(encoding='utf-8'))
fixes=ast.literal_eval(next(n.value for n in fixtree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='changes' for t in n.targets)))
fixes['Bằng chứng chỉ giúp kết luận theo từng thành phần và bộ kiểm thử. Kết nối OpenSearch trực tiếp, phục hồi sau khởi động lại, tài nguyên máy đích và đánh giá cuối có kiểm soát nhãn còn cần kiểm chứng. BGL và NAB phục vụ khảo sát, không phải dữ liệu vận hành VNPT hoặc bằng chứng hiệu quả mạng viễn thông. [4]']='Kết nối OpenSearch local và phục hồi cùng dữ liệu đã được kiểm bổ sung ngày 27/12 (E07); môi trường sạch đúng gói được kiểm ngày 28/12 (E05). Kết quả chỉ hỗ trợ kết luận theo tải fixture và bộ kiểm tương ứng, không thay benchmark sản xuất hoặc đánh giá cuối giữ nhãn. BGL/NAB là nguồn nghiên cứu công khai, không phải dữ liệu VNPT. [V3]'
fixes['OpenSearch là tùy chọn chưa xác minh trực tiếp.']='OpenSearch local được kiểm bổ sung ngày 27-28/12; xem D10 và E05/E07.'
confirmed=['Đăng ký, thông tin nhóm và tìm hiểu đề tài','Phân vai, tìm hiểu nghiệp vụ/công nghệ và lập kế hoạch','Khảo sát sơ bộ log, metric, ML và yêu cầu người dùng','Khảo sát dữ liệu mẫu, nghiên cứu baseline, yêu cầu và schema sơ bộ','Nghiên cứu training/validation, phác thảo giao diện, tìm hiểu OpenSearch/API','Thiết kế luồng ML, giao diện, Backend, lưu trữ và API']
def colwidths(t,widths):
    t.autofit=False
    for col,w in zip(t.columns,widths):col.width=Cm(w)
    for row in t.rows:
        for c,w in zip(row.cells,widths):c.width=Cm(w)
for p in DOC.glob('*.docx'):
    d=Document(p)
    for el in allparas(d):
        for old,newtext in fixes.items():replace_text(el,old,newtext)
    for t in d.tables:
        for row in t.rows:
            for c in row.cells:
                for par in c.paragraphs:
                    par.alignment=WD_ALIGN_PARAGRAPH.LEFT
                    par.paragraph_format.first_line_indent=Cm(0);par.paragraph_format.left_indent=Cm(0);par.paragraph_format.right_indent=Cm(0)
        if len(t.rows[0].cells)==3 and t.rows[0].cells[1].text=='MSSV':colwidths(t,[3,3.3,9.7])
    if p.name.startswith('D03_'):
        colwidths(d.tables[7],[2,2.7,4.5,3,3.8]);colwidths(d.tables[11],[3,1.8,3.2,4,4])
        for row in d.tables[44].rows[1:]:
            w=row.cells[0].text
            if w in [f'W{i:02}' for i in range(1,7)]:
                row.cells[1].text=confirmed[int(w[1:])-1];row.cells[2].text='Hoàn thành hoạt động tinh gọn theo xác nhận 13/12 (E01)'
        for row in d.tables[11].rows[1:]:
            if row.cells[1].text=='W07':row.cells[3].text='Có dấu vết rà soát tài liệu trong kỳ (E10)'
    # Retain the technical document's native TNR13 /1.5 line body and all headings.
    # Natural flow between sections is allowed, while chapter openings remain intentional.
    if p.name.startswith(('D05_','D08_')):
        for par in d.paragraphs:
            if par.text.startswith(('CHƯƠNG ','MỞ ĐẦU','TÀI LIỆU THAM KHẢO')):par.paragraph_format.page_break_before=True
    para(d,'Hiện trạng đến ngày 28/12/2026: prototype local đã có tiếp nhận hai luồng, luật B riêng, API/UI, OpenSearch TLS và phát lại có biên nhận. Gói ngày 28/12 được QA độc lập đạt PASS LIMITED; các kết quả 27-28/12 thuộc W09, không tính là hoàn thành trước hạn W08 ngày 26/12. W08=19/20 chỉ là checklist local, không phải tỷ lệ toàn dự án. Chi tiết, định danh và giới hạn ở D10; nguồn E04-E09.')
    d.save(p)

evidence.update({
 'E16':('_work/master_research/experiments/architecture/output/execution_manifest.json','Báo cáo thực thi ví dụ tổng hợp ngày 29/11/2026'),
 'E17':('poc/reports/phase2/qa_ui_retest.md','Báo cáo tái kiểm UI lịch sử, theo đúng phiên bản'),
 'E18':('poc/reports/phase2/qa_source_artifact_review.md','Báo cáo QA gói nguồn lịch sử, theo đúng phiên bản'),
})
provenance=[]
for eid,(src,title) in evidence.items():
    p=ROOT/src;assert p.is_file(),p
    target=EV/(eid+'_'+p.name);shutil.copy2(p,target)
    provenance.append({'id':eid,'title':title,'source':src,'file':target.name,'sha256':sha(p),'bytes':p.stat().st_size})
(EV/'DANH_MUC_NGUON.json').write_text(json.dumps(provenance,ensure_ascii=False,indent=2),encoding='utf-8')

def setcell(c,text):
    """Fill native text slots, preserving paragraph/run and cell formatting."""
    pattern=deepcopy(c.paragraphs[0]._p)
    # Copy formatting from the first source run; this slot contains no fields/drawings.
    rpr=next((deepcopy(r._r.rPr) for r in c.paragraphs[0].runs if r._r.rPr is not None),None)
    ppr=deepcopy(pattern.pPr) if pattern.pPr is not None else None
    for el in list(c._tc):
        if el.tag!=qn('w:tcPr'):c._tc.remove(el)
    for line in text.split('\n'):
        el=OxmlElement('w:p')
        if ppr is not None:el.append(deepcopy(ppr))
        r=OxmlElement('w:r')
        if rpr is not None:r.append(deepcopy(rpr))
        t=OxmlElement('w:t');t.text=line;t.set(qn('xml:space'),'preserve');r.append(t);el.append(r);c._tc.append(el)

def form(kind,src=None):
    return Document(src or BASE/'internal/official_templates'/(kind+'.docx'))
def meta(d,period,code,month=False):
    texts=[(f'BÁO CÁO THÁNG {code[-2:]}\nTháng/giai đoạn: '+period if month else 'Tuần: '+period)+f'\nMã tài liệu: {code}\nPhiên bản 3.0 — tổng hợp {DATE}',
      'Nhóm: N3.10\nNguyễn Văn Thanh\nHà Ngọc Hiếu\nNguyễn Văn Tiệp',
      'Leader: Nguyễn Văn Thanh\nGVHD: Lê Văn Quốc Anh']
    for c,t in zip(d.tables[0].rows[0].cells,texts):setcell(c,t)

source_periodic={3:BASE/'internal/source8/N3.10_W03_Weekly_Report(1).docx',5:BASE/'internal/source8/N3.10_W05_Weekly_Report(1).docx'}
for w,src in source_periodic.items():
    d=form('weekly',src);code='D04' if w==3 else 'D07'
    meta(d,f'W{w:02} ({periods[w-1]})',code)
    right=[r.cells[1].text for r in d.tables[1].rows]
    # Retain source goals, research details, numerical evidence and next-period plan.
    right[1]=('Hoạt động W'+f'{w:02}'+' hoàn thành theo xác nhận của nhóm ngày 13/12/2026 (E01).\n'+
        '\n'.join(NAMES[i]+': '+tasks[w][i] for i in range(3))+
        '\nĐầu ra chung: '+('báo cáo khảo sát sơ bộ.' if w==3 else 'báo cáo nghiên cứu kỹ thuật.'))
    meaningful=right[2].split('Lịch sử cập nhật:')[0]
    meaningful=re.sub(r'Chưa xác định sản phẩm theo người/ngày hoặc kiểm thử trong kỳ; chưa có căn cứ nghiệm thu\.','',meaningful)
    meaningful=re.sub(r'Kết quả cụ thể theo người/ngày, kiểm thử tích hợp và nghiệm thu vẫn là các trạng thái riêng, chưa được xác định từ báo cáo hoạt động\. \[2\]','',meaningful)
    meaningful=meaningful.replace('Đầu ra chung: báo cáo khảo sát sơ bộ theo phương án','Đầu ra chung: báo cáo khảo sát sơ bộ')
    meaningful=meaningful.replace(' [1]',' (E16)' if w==5 else ' (E01)').replace(' [2]',' (E01)')
    right[2]=meaningful.strip()+'\nNguồn đối chiếu: E01/E02'+('/E13/E16.' if w==5 else '. Nội dung D05 bổ sung sau kỳ được ghi theo thời điểm riêng.')
    right[3]='Hoạt động nghiên cứu chuyên môn được ghi ở mục 2-3. Báo cáo không công bố tỷ lệ hoàn thành hoặc chứng chỉ Coursera.'
    right[4]='Phạm vi kỳ báo cáo là nghiên cứu và chuẩn bị thiết kế; kiểm thử tích hợp và nghiệm thu sản phẩm thuộc các mốc tiếp theo.'
    right[5]='Giữ nguồn gốc dữ liệu và phân biệt cảnh báo với sự cố đã xác nhận. Kiểm tra múi giờ, đơn vị và quyền sử dụng trước nhập dữ liệu; so sánh phương pháp trên cùng đơn vị đánh giá.'
    for row,content in zip(d.tables[1].rows,right):setcell(row.cells[1],content)
    save(d,f'{code}_Weekly_Report_W{w:02}')

for w in [1,2,4,6,7,8]:
    d=form('weekly');code=f'W{w:02}';meta(d,f'W{w:02} ({periods[w-1]})',code)
    rows=[goals[w-1],'','','','','','']
    rows[1]='\n'.join(NAMES[i]+': '+tasks[w][i] for i in range(3))+'\nHoạt động tinh gọn hoàn thành theo xác nhận nhóm ngày 13/12/2026 (E01).' if w<=6 else outputs[w-1]+'\nĐầu mối theo vai trò: Thanh điều phối/ML; Hiếu Frontend và QA tích hợp; Tiệp Backend/DevOps. Kết quả công cụ hỗ trợ không được quy thành đóng góp cá nhân.'
    rows[2]=outputs[w-1]+'\nNguồn: '+('E01/E02.' if w<=6 else 'E02/E10.' if w==7 else 'E04/E05/E09; chi tiết kết quả sau kỳ ở D10.')
    rows[3]='Hoạt động chuyên môn ghi ở mục 2-3. Báo cáo không công bố tỷ lệ hoặc chứng chỉ Coursera.'
    rows[4]=('Baseline thực nghiệm trình bày trong D05 là kết quả bổ sung sau W04.' if w==4 else 'Dấu vết QA tài liệu trong kỳ không xác nhận prototype đã hoàn thành tại W07.' if w==7 else 'C20 trong checklist local còn một phần. Kết quả ngày 27-28/12 là bổ sung sau hạn 26/12, không tính đạt đúng hạn W08.' if w==8 else 'Nghiệm thu tích hợp và đánh giá cuối thuộc các mốc tiếp theo.')
    rows[5]='Tách log và metric, giữ nguồn gốc và bằng chứng; không suy cảnh báo thành sự cố hoặc nguyên nhân đã xác nhận. Dữ liệu nội bộ chỉ được tiếp nhận khi có quyền.'
    rows[6]=goals[w] if w<8 else 'W09 tổng hợp hồ sơ giữa kỳ và trình diễn prototype local; tiếp tục các chức năng theo lịch W10-W18.'
    for row,content in zip(d.tables[1].rows,rows):setcell(row.cells[1],content)
    save(d,f'{code}_Weekly_Report_W{w:02}')

# Preserve the M01 source form and substantive narrative, simplifying editorial history only.
src=BASE/'internal/source8/N3.10_M01_Monthly_Report(1).docx';d=form('monthly',src);meta(d,'W01-W04, 26/10-28/11/2026','M01',True)
rows=[r.cells[1].text for r in d.tables[1].rows]
rows[1]=re.sub(r'Trạng thái hoạt động ghi nhận.*?\[1\]','Hoạt động tinh gọn W01-W04 hoàn thành theo xác nhận nhóm ngày 13/12/2026 (E01).',rows[1],flags=re.S)
rows[2]=rows[2].split('Lịch sử cập nhật:')[0].replace('; chưa xác định đầu ra theo từng người/ngày','')+'\nNguồn xác nhận: E01; mốc và sản phẩm chuyên môn: D01-D05.'
rows[3]='\n'.join(n+': báo cáo không công bố tỷ lệ hoặc chứng chỉ Coursera trong kỳ tổng hợp này.' for n in NAMES)
rows[4]='Đóng góp nghiên cứu theo xác nhận nhóm ngày 13/12/2026 (E01):\n'+'\n'.join(NAMES[i]+': '+'; '.join(tasks[w][i] for w in range(1,5)) for i in range(3))
rows[5]='Phạm vi là nghiên cứu local. Kết quả BGL bổ sung sau W04 không thay đánh giá cuối giữ nhãn. Quyền dữ liệu, giao thức đánh giá và phê duyệt được thực hiện theo từng mốc, không thay bằng phân công nội bộ.'
for row,content in zip(d.tables[1].rows,rows):setcell(row.cells[1],content)
save(d,'D06_Monthly_Report_M01')

d=form('monthly');meta(d,'W05-W08, 29/11-26/12/2026','M02',True)
rows=[
 'Thiết kế giải pháp, xây dựng và kiểm thử prototype log/metric trong môi trường local.',
 '\n'.join(f'W{w:02}: '+outputs[w-1] for w in range(5,9))+'\nKết quả kỹ thuật ngày 27-28/12 được ghi riêng trong D10, thuộc W09. M02 là báo cáo tháng số 02; M08/C20 là ký hiệu mốc/checklist nội bộ, không phải tên báo cáo tháng.',
 'W05: D07 nghiên cứu kỹ thuật. W06: D08 phân tích/thiết kế. W07: báo cáo rà soát tài liệu trong kỳ (E10). W08: luật B và prototype local; báo cáo W08 và D10 tách kết quả trong kỳ với bổ sung sau hạn. Nguồn E01/E02/E04/E05/E09/E11.',
 '\n'.join(n+': báo cáo không công bố tỷ lệ hoặc chứng chỉ Coursera trong kỳ này.' for n in NAMES),
 '\n'.join(NAMES[i]+': '+'; '.join(tasks[w][i] for w in [5,6]) for i in range(3))+'\nCác hoạt động W05-W06 trên được nhóm xác nhận ngày 13/12 (E01). Công việc công cụ hỗ trợ W07-W08 được báo theo phiên thực thi; không tự phân bổ giờ, điểm hoặc tỷ trọng đóng góp cá nhân.',
 'Prototype có QA local giới hạn theo từng phiên bản. Checklist W08 không tương đương nghiệm thu toàn dự án; phần trình duyệt mới và đánh giá cuối chưa nằm trong kết quả đã xác nhận.',
 'W09 tổng hợp hồ sơ giữa kỳ và trình diễn local; W10-W12 hoàn thiện chức năng chính; W13 kiểm điều kiện và đóng băng phiên bản theo kế hoạch.'
]
for row,content in zip(d.tables[1].rows,rows):setcell(row.cells[1],content)
save(d,'Monthly_Report_M02')

# These three documents were newly authored evidence summaries, not any of the eight old-source reports.
reuse=[]
for prefix in ['D09_','D10_','D11_']:
    p=next((ROOT/'poc/reports/submission_v3_20261228/N3.10_HKDN_3.0/01_DOCX').glob(prefix+'*.docx'))
    d=Document(p)
    for el in allparas(d):replace_text(el,'Ngày tổng hợp: 28/12/2026.','Ngày tổng hợp: '+DATE+'.')
    if prefix=='D09_':
        para(d,'Bản 3.0 được cập nhật ngày 29/12/2026 từ đúng tám DOCX cấp gốc của bộ chuẩn hóa 2.2. Mẫu báo cáo tuần/tháng giữ theo quy trình HKDN UTH-VNPT NET. Quy cách học thuật phù hợp áp dụng cho tài liệu chuyên môn. Hồ sơ nguồn và kiểm định được lưu riêng tại 04_INTERNAL_QA.')
        table(d,['Nguồn bổ sung','Nội dung'],[(x['id'],x['title']+'; '+x['file']) for x in provenance if x['id'] in ['E16','E17','E18']])
    d.save(DOC/p.name);reuse.append({'source':str(p),'source_sha256':sha(p),'output':p.name,'scope':'Newly authored auxiliary evidence summary, not a substituted D01-D08 source'})
(QA/'AUXILIARY_REUSE.json').write_text(json.dumps(reuse,ensure_ascii=False,indent=2),encoding='utf-8')
(OUT/'HUONG_DAN.txt').write_text('N3.10 - Hồ sơ 3.0 từ bộ STANDARDIZED 2.2 đã được xác nhận\n01_DOCX: bản sửa được. 02_PDF: bản kết xuất tương ứng. 03_MINH_CHUNG: nguồn trích dẫn và gói phần mềm local.\nĐọc D09 để tra danh mục. W07/W08 và M02 ghi kỳ thật; kết quả 27-28/12 là bổ sung sau kỳ W08.\n04_INTERNAL_QA là hồ sơ kiểm định riêng, không phải báo cáo chính nộp giảng viên.\nKhông chứa nhãn đánh giá cuối, dữ liệu thô public hoặc thông tin xác thực.\n',encoding='utf-8')
assert len(list(DOC.glob('*.docx')))==18
print(json.dumps({'source':str(SOURCE_ROOT),'source_count':8,'guides':2,'docx':18,'output':str(OUT)},ensure_ascii=False,indent=2))
