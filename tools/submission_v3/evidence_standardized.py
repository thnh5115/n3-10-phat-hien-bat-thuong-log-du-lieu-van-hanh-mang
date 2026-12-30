from pathlib import Path
import json,hashlib,shutil,zipfile
from docx import Document
ROOT=Path(__file__).resolve().parents[3];B=ROOT/'poc/reports/submission_v3_20261229_from_standardized';O=B/'N3.10_HKDN_3.0';E=O/'03_MINH_CHUNG'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
manifest=json.loads((E/'DANH_MUC_NGUON.json').read_text(encoding='utf-8'))
registry=ROOT/'poc/data_registry/registry.json';target=E/'E19_registry.json';shutil.copy2(registry,target)
manifest.append({'id':'E19','title':'Sổ nguồn dữ liệu, revision và điều kiện sử dụng','source':str(registry.relative_to(ROOT)),'file':target.name,'sha256':sha(target),'bytes':target.stat().st_size})
files=['poc/backend/app.py','poc/backend/real_public.py','poc/ingestion/pipeline.py','poc/ml/pipeline.py','poc/ml/realdata/pipeline.py','poc/contracts/ingestion_record.schema.json','poc/contracts/public_anomaly.schema.json','poc/contracts/phase2_public_anomalies.schema.json']
code=E/'E20_Nguon_va_hop_dong_20261229.zip'
with zipfile.ZipFile(code,'w',zipfile.ZIP_DEFLATED) as z:
    pins={}
    for name in files:
        p=ROOT/name;assert p.is_file();z.write(p,name);pins[name]={'sha256':sha(p),'bytes':p.stat().st_size}
    z.writestr('SOURCE_MANIFEST.json',json.dumps(pins,indent=2))
    z.writestr('READ_ME.txt','N3.10 source snapshot for documentation, 29/12/2026. Selected code/contracts only; not a standalone application or exact historical frozen execution. No evaluator, private labels, datasets or credentials.\n')
manifest.append({'id':'E20','title':'Bản mã nguồn và hợp đồng được trích ngày 29/12, không phải nguyên trạng lần chạy đóng băng lịch sử','source':files,'file':code.name,'sha256':sha(code),'bytes':code.stat().st_size})
freeze=ROOT/'poc/reports/phase2/ml_run_001/bgl_2k/freeze.json';f=json.loads(freeze.read_text())
keys=['source_id','data_kind','canonical_complete','contract_version','seed','source_sha256','registry_sha256','code_sha256','python','numpy','sklearn','model_kind','fitted_tree_state_sha256','model_serialization','feature_names','mad_zero_policy','threshold_selection','comparators','grouping','evaluation_status','label_granularity','claim']
summary={k:f[k] for k in keys};summary['source_metadata_sha256']=sha(freeze)
summary['split_counts']={k:len(v) for k,v in f['split_ids'].items()}
summary['export_scope']='Selected metadata and counts only. No split IDs, labels or private evaluation records; not a reloadable model.'
target=E/'E21_BGL_Freeze_Metadata_Summary.json';target.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
manifest.append({'id':'E21','title':'Tóm tắt metadata BGL lịch sử, loại bỏ ID phân tập và dữ liệu đánh giá riêng','source':str(freeze.relative_to(ROOT)),'source_sha256':sha(freeze),'transformation':'Allowlisted metadata and split counts only; excludes split IDs/private evaluation content','file':target.name,'sha256':sha(target),'bytes':target.stat().st_size})
(E/'DANH_MUC_NGUON.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
fixes={
'Chuẩn hóa theo contract; giữ trạng thái timezone chưa biết, redact trường được giúp; không tuyên bố anonymization tuyệt đối':'Chuẩn hóa theo hợp đồng; giữ trạng thái múi giờ chưa xác định, che trường nhạy cảm trong phạm vi hỗ trợ; không khẳng định ẩn danh hoàn toàn',
'Query được giúp → response công khai hoặc lỗi HTTP':'Truy vấn được hỗ trợ → phản hồi công khai hoặc lỗi HTTP',
'execution_manifest.json (đường dẫn tương đối: _work/master_research/experiments/architecture/output/execution_manifest.json)':'execution_manifest.json (minh chứng E16 kèm hồ sơ)',
'ml_bgl_validation.json (đường dẫn tương đối: poc/reports/phase2/ml_bgl_validation.json)':'ml_bgl_validation.json (minh chứng E03 kèm hồ sơ)',
'registry.json (đường dẫn tương đối: poc/data_registry/registry.json)':'registry.json (minh chứng E19 kèm hồ sơ)',
'qa_ui_retest.md (đường dẫn tương đối: poc/reports/phase2/qa_ui_retest.md)':'qa_ui_retest.md (minh chứng E17)',
'qa_source_artifact_review.md (đường dẫn tương đối: poc/reports/phase2/qa_source_artifact_review.md)':'qa_source_artifact_review.md (minh chứng E18)',
'metadata freeze.json (đường dẫn tương đối: poc/reports/phase2/ml_run_001/bgl_2k/freeze.json)':'metadata freeze.json (tóm tắt E21; không kèm ID phân tập hoặc nhãn giữ riêng)',
}
for p in (O/'01_DOCX').glob('*.docx'):
    d=Document(p)
    for el in d.element.xpath('.//w:p'):
        ns=el.xpath('.//w:t');text=''.join(n.text or '' for n in ns);updated=text
        for old,new in fixes.items():updated=updated.replace(old,new)
        if updated!=text:
            ns[0].text=updated
            for n in ns[1:]:n.text=''
    if p.name.startswith(('D05_','D08_')):
        d.add_paragraph('Mã nguồn và hợp đồng được dẫn theo bản trích E20; đây là ảnh chụp nguồn ngày 29/12, không khôi phục nguyên trạng lần chạy BGL lịch sử. Tóm tắt metadata E21 giữ cấu hình và số lượng phân tập, không phát hành nhãn hoặc ID đánh giá riêng.')
    if p.name.startswith('D09_'):
        t=d.add_table(rows=1,cols=2);t.style='Table Grid'
        t.cell(0,0).text='Nguồn bổ sung';t.cell(0,1).text='Nội dung'
        for item in manifest[-3:]:
            r=t.add_row();r.cells[0].text=item['id'];r.cells[1].text=item['title']+'; '+item['file']
    d.save(p)
print('21 evidence entries; targeted references resolved; source code and frozen metadata unmodified')
