from pathlib import Path
from pypdf import PdfReader,PdfWriter
from docx import Document
import json,hashlib,zipfile
ROOT=Path(__file__).resolve().parents[3];B=ROOT/'poc/reports/submission_v3_20261229_from_standardized';O=B/'N3.10_HKDN_3.0'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
sources=json.loads((B/'internal/source8_manifest.json').read_text(encoding='utf-8'))
guides=json.loads((B/'internal/guide_manifest.json').read_text(encoding='utf-8'))
for s in sources+guides:assert sha(Path(s['path']))==s['sha256'],s['path']
docs=sorted((O/'01_DOCX').glob('*.docx'));pdfs=sorted((O/'02_PDF').glob('*.pdf'))
assert len(docs)==len(pdfs)==18
assert {p.stem for p in docs}=={p.stem for p in pdfs}
items=[]
for p in docs:
 d=Document(p);text='\n'.join(''.join(x.xpath('.//w:t/text()')) for x in d.element.xpath('.//w:p'))
 assert not any(x in text for x in ['URL kho mã: __________','được giúp','mức và.','No table of figures entries found','Error! Reference source not found','.;']),p
 if 'Weekly_Report' in p.name or 'Monthly_Report' in p.name:
  assert len(d.tables)==2 and len(d.tables[1].rows)==7 and len(d.tables[1].columns)==2,p
  assert all(r.cells[1].text.strip() for r in d.tables[1].rows),p
 r=PdfReader(O/'02_PDF'/(p.stem+'.pdf'));pt='\n'.join(pg.extract_text() for pg in r.pages)
 assert len(pt.strip())>100 and '\ufffd' not in pt,p
 assert all(len(pg.extract_text().strip())>10 for pg in r.pages),p
 items.append({'name':p.name,'docx_sha256':sha(p),'pdf_sha256':sha(O/'02_PDF'/(p.stem+'.pdf')),'pages':len(r.pages)})
preserved=[]
for pre,needle in [('D01_','W01'),('D02_','W02'),('D03_','Project_Management'),('D05_','W04'),('D08_','W06')]:
 row=next(x for x in sources if needle in Path(x['path']).name)
 out=next(p for p in docs if p.name.startswith(pre));a=Document(row['path']);d=Document(out)
 math=lambda z:[''.join(n.text or '' for n in el.iter('{http://schemas.openxmlformats.org/officeDocument/2006/math}t')) for el in z.element.xpath('.//m:oMath')]
 assert math(a)==math(d),out
 with zipfile.ZipFile(row['path']) as az,zipfile.ZipFile(out) as bz:
  am={hashlib.sha256(az.read(n)).hexdigest() for n in az.namelist() if n.startswith('word/media/')}
  bm={hashlib.sha256(bz.read(n)).hexdigest() for n in bz.namelist() if n.startswith('word/media/')}
  assert am.issubset(bm),out
 preserved.append({'output':out.name,'source':row['path'],'math_text_and_count':len(math(a)),'source_media_preserved':len(am)})
ev=json.loads((O/'03_MINH_CHUNG/DANH_MUC_NGUON.json').read_text(encoding='utf-8'))
assert len(ev)==21
for e in ev:assert sha(O/'03_MINH_CHUNG'/e['file'])==e['sha256']
pins=json.loads((ROOT/'poc/reports/schedule/upgrades_qa_20261228/source90.json').read_text())['files']
assert all(sha(ROOT/k)==v['sha256'] for k,v in pins.items())
order=['D09_','D01_','D02_','D03_','W01_','W02_','D04_','W04_','D05_','D06_','D07_','W06_','D08_','W07_','W08_','Monthly_','D10_','D11_']
w=PdfWriter()
for pre in order:
 p=next(p for p in pdfs if p.name.startswith(pre));w.append(p,outline_item=p.stem)
combined=B/'N3.10_Ho_so_3.0_Tu_nguon_STANDARDIZED.pdf'
with combined.open('wb') as f:w.write(f)
summary={'source_root':str(Path(sources[0]['path']).parent),'source8_unchanged':True,'guides2_unchanged':True,'source90_unchanged':True,'docx':18,'pdf':18,'weekly':8,'monthly':2,'pages':sum(i['pages'] for i in items),'documents':items,'source_preservation':preserved,'evidence_entries':21,'combined_pdf_sha256':sha(combined)}
(B/'internal/author_final_checks.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
manifest={str(p.relative_to(O)).replace('\\','/'):{'sha256':sha(p),'bytes':p.stat().st_size} for p in sorted(O.rglob('*')) if p.is_file() and not p.name.startswith('~') and p.name!='MANIFEST.json'}
(O/'MANIFEST.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
archive=B/'N3.10_HKDN_3.0_STANDARDIZED_DOCX_PDF.zip'
with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
 for p in sorted(O.rglob('*')):
  if p.is_file() and not p.name.startswith('~'):z.write(p,'N3.10_HKDN_3.0/'+str(p.relative_to(O)).replace('\\','/'))
with zipfile.ZipFile(archive) as z:
 assert z.testzip() is None and len(z.namelist())==len(set(z.namelist()))
 for rel,v in manifest.items():assert hashlib.sha256(z.read('N3.10_HKDN_3.0/'+rel)).hexdigest()==v['sha256']
(B/(archive.name+'.sha256')).write_text(sha(archive)+'  '+archive.name+'\n')
print(json.dumps({'docx':18,'pdf':18,'pages':summary['pages'],'zip':str(archive),'zip_sha256':sha(archive),'zip_bytes':archive.stat().st_size,'combined_pdf':str(combined)},ensure_ascii=False,indent=2))
