from pathlib import Path
import pypdfium2 as pdfium, json, hashlib, re
from pypdf import PdfReader
from PIL import Image, ImageOps, ImageDraw
from docx import Document
ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'poc/reports/submission_v3_20261228'
OUT=BASE/'N3.10_HKDN_3.0'
render=BASE/'internal/render';render.mkdir(exist_ok=True)
results=[]
for p in sorted((OUT/'02_PDF').glob('*.pdf')):
    pdf=pdfium.PdfDocument(p);reader=PdfReader(p);folder=render/p.stem;folder.mkdir(exist_ok=True)
    pages=[]
    for i,page in enumerate(pdf):
        page.render(scale=1.35).to_pil().save(folder/f'page-{i+1:03d}.png')
        text=reader.pages[i].extract_text();boxes=[]
        pages.append({'page':i+1,'chars':len(text),'bounds':boxes,'blank':len(text.strip())<10})
    # Contact sheets are an index; full-size pages remain available for review.
    for start in range(0,len(pdf),6):
        sheet=Image.new('RGB',(3*430,2*635),'#dddddd');draw=ImageDraw.Draw(sheet)
        for j in range(start,min(start+6,len(pdf))):
            im=Image.open(folder/f'page-{j+1:03d}.png');im.thumbnail((416,605))
            x=((j-start)%3)*430;y=((j-start)//3)*635
            sheet.paste(im,(x,y+23));draw.text((x+5,y+5),f'{p.stem[:14]} p{j+1}',fill='black')
        sheet.save(folder/f'contact-{start//6+1:02d}.jpg')
    text='\n'.join(x.extract_text() for x in reader.pages)
    (folder/'text.txt').write_text(text,encoding='utf-8')
    d=Document(OUT/'01_DOCX'/(p.stem+'.docx'))
    results.append({'file':p.name,'pages':len(pdf),'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'page_audit':pages,'replacement_glyphs':text.count('\ufffd'),'docx_math':len(d.element.xpath('.//m:oMath')),'docx_drawings':len(d.element.xpath('.//w:drawing'))})
(BASE/'internal/render_audit.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps([{'file':r['file'],'pages':r['pages'],'blanks':[p['page'] for p in r['page_audit'] if p['blank']]} for r in results],ensure_ascii=False,indent=2))
