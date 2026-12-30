from pathlib import Path
import hashlib,json,zipfile
from pypdf import PdfReader,PdfWriter
from docx import Document
ROOT=Path(__file__).resolve().parents[3];BASE=ROOT/'poc/reports/submission_v3_20261228';OUT=BASE/'N3.10_HKDN_3.0'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
docs=sorted((OUT/'01_DOCX').glob('*.docx'));pdfs=sorted((OUT/'02_PDF').glob('*.pdf'))
assert len(docs)==len(pdfs)==18
assert {p.stem for p in docs}=={p.stem for p in pdfs}
checks=[]
for p in docs:
    d=Document(p);text='\n'.join(''.join(e.xpath('.//w:t/text()')) for e in d.element.xpath('.//w:p'))
    assert not any(s in text for s in ['URL kho mã: ______','No table of figures entries found','Error! Reference source not found','TODO','TBD'])
    if 'Weekly_Report' in p.name or 'Monthly_Report' in p.name:
        assert len([x for x in d.paragraphs if x.style.name=='Heading 1'])==7,p.name
    r=PdfReader(OUT/'02_PDF'/(p.stem+'.pdf'));pt='\n'.join(x.extract_text() for x in r.pages)
    assert len(pt.strip())>100 and '\ufffd' not in pt,p.name
    checks.append({'file':p.name,'pages':len(r.pages),'docx_sha256':sha(p),'pdf_sha256':sha(OUT/'02_PDF'/(p.stem+'.pdf'))})
preservation=[]
for src in (ROOT/'N3.10_FINAL/01_FINAL_DOCX').glob('*.docx'):
    candidates=[p for p in docs if p.name.endswith(src.name.replace('N3.10_',''))]
    if not candidates:continue
    old=Document(src);new=Document(candidates[0])
    oldmath=len(old.element.xpath('.//m:oMath'));newmath=len(new.element.xpath('.//m:oMath'))
    assert oldmath==newmath
    with zipfile.ZipFile(src) as a,zipfile.ZipFile(candidates[0]) as b:
        media=[n for n in a.namelist() if n.startswith('word/media/')]
        assert all(a.read(n)==b.read(n) for n in media)
    preservation.append({'file':candidates[0].name,'equations_preserved':oldmath,'media_parts_preserved':len(media)})
sourcepins=json.loads((ROOT/'poc/reports/schedule/upgrades_qa_20261228/source90.json').read_text())['files']
assert all(sha(ROOT/k)==v['sha256'] for k,v in sourcepins.items())
originals=json.loads((BASE/'internal/source_documents.json').read_text(encoding='utf-8'))
assert all(sha(ROOT/x['path'])==x['sha256'] for x in originals)
validation=json.loads((ROOT/'poc/reports/phase2/ml_bgl_validation.json').read_text())
for row in validation['results'].values():
    tp,fp,tn,fn=[row[k] for k in ['tp','fp','tn','fn']]
    assert tp+fp+tn+fn==279
    assert abs(row['f1']-2*tp/(2*tp+fp+fn))<1e-12
order=['D09_','D01_','D02_','D03_','W01_','W02_','D04_','W04_','D05_','D06_','D07_','W06_','D08_','W07_','W08_','Monthly_','D10_','D11_']
writer=PdfWriter()
for prefix in order:
    p=next(p for p in pdfs if p.name.startswith(prefix));writer.append(p,outline_item=p.stem)
combined=BASE/'N3.10_Ho_so_3.0_Tong_hop.pdf'
with combined.open('wb') as f:writer.write(f)
auto={'documents':checks,'total_pages':sum(x['pages'] for x in checks),'preservation':preservation,'source_pins_verified':90,'original_docx_unchanged':8,'weekly_reports':8,'monthly_reports':2,'renderer':'Microsoft Word 16.0 ExportAsFixedFormat; PDFium page render','scope':'Document author checks, not independent QA or production acceptance'}
(BASE/'internal/author_checks.json').write_text(json.dumps(auto,ensure_ascii=False,indent=2),encoding='utf-8')
manifest={str(p.relative_to(OUT)).replace('\\','/'):{'sha256':sha(p),'bytes':p.stat().st_size} for p in sorted(OUT.rglob('*')) if p.is_file() and not p.name.startswith('~') and p.name!='MANIFEST.json'}
(OUT/'MANIFEST.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
archive=BASE/'N3.10_HKDN_3.0_DOCX_PDF_MINH_CHUNG.zip'
with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
    for p in sorted(OUT.rglob('*')):
        if p.is_file() and not p.name.startswith('~'):z.write(p,'N3.10_HKDN_3.0/'+str(p.relative_to(OUT)).replace('\\','/'))
with zipfile.ZipFile(archive) as z:
    assert z.testzip() is None
    assert len(z.namelist())==len(set(z.namelist()))
    for rel,v in manifest.items():assert hashlib.sha256(z.read('N3.10_HKDN_3.0/'+rel)).hexdigest()==v['sha256']
(BASE/'N3.10_HKDN_3.0_DOCX_PDF_MINH_CHUNG.zip.sha256').write_text(sha(archive)+'  '+archive.name+'\n')
print(json.dumps({'docs':18,'pdfs':18,'total_pages':auto['total_pages'],'zip':str(archive),'zip_sha256':sha(archive),'bytes':archive.stat().st_size,'combined_pdf':str(combined)},ensure_ascii=False,indent=2))
