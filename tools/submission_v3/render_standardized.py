from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from PIL import Image,ImageDraw
from pypdf import PdfReader
import subprocess,json,hashlib
ROOT=Path(__file__).resolve().parents[3]
B=ROOT/'poc/reports/submission_v3_20261229_from_standardized';O=B/'N3.10_HKDN_3.0'
R=B/'internal/render';R.mkdir(exist_ok=True)
POPPLER=Path('C:/Users/thnh2k5/.cache/codex-runtimes/codex-primary-runtime/dependencies/native/poppler/Library/bin/pdftoppm.exe')
def render(p):
    folder=R/p.stem;folder.mkdir(exist_ok=True)
    digest=hashlib.sha256(p.read_bytes()).hexdigest()
    receipt=folder/'render_meta.json'
    if receipt.exists():
        prior=json.loads(receipt.read_text(encoding='utf-8'))
        if prior['sha256']==digest and all((folder/f'page-{i+1:03}.png').is_file() for i in range(prior['pages'])):
            print(p.name+' unchanged render reused',flush=True);return prior
    assert folder.resolve().is_relative_to(R.resolve())
    for pattern in ['page-*.png','canonical-*.png','contact-*.jpg']:
        for stale in folder.glob(pattern):stale.unlink()
    result=subprocess.run([str(POPPLER),'-png','-r','105',str(p),str(folder/'page')],capture_output=True,timeout=180)
    if result.returncode:raise RuntimeError(result.stderr.decode(errors='replace'))
    pdf=PdfReader(p);texts=[pg.extract_text() for pg in pdf.pages]
    (folder/'text.txt').write_text('\n'.join(texts),encoding='utf-8')
    images=sorted(folder.glob('page-*.png'),key=lambda x:int(x.stem.split('-')[-1]))
    assert len(images)==len(pdf.pages),(p,len(images),len(pdf.pages))
    for i,im in enumerate(images):
        expected=folder/f'page-{i+1:03}.png'
        if im!=expected:
            # Stable canonical names without overwriting inputs while enumerating.
            with Image.open(im) as img:img.save(folder/f'canonical-{i+1:03}.png')
            im.unlink()
    for im in list(folder.glob('canonical-*.png')):im.replace(folder/im.name.replace('canonical-','page-'))
    for start in range(0,len(images),6):
        sheet=Image.new('RGB',(1500,1450),'#dddddd');draw=ImageDraw.Draw(sheet)
        for j in range(start,min(start+6,len(images))):
            im=Image.open(folder/f'page-{j+1:03}.png');im.thumbnail((486,692));x=((j-start)%3)*500;y=((j-start)//3)*725
            sheet.paste(im,(x,y+25));draw.text((x+5,y+5),f'{p.stem[:16]} p{j+1}',fill='black')
        sheet.save(folder/f'contact-{start//6+1:02}.jpg')
    item={'file':p.name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'pages':len(pdf.pages),'characters':[len(s) for s in texts],'blank_pages':[i+1 for i,s in enumerate(texts) if len(s.strip())<10],'replacement_glyphs':sum(s.count('\ufffd') for s in texts),'renderer':'Microsoft Word16 export / Poppler105dpi'}
    receipt.write_text(json.dumps(item,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:item[k] for k in ['file','pages','blank_pages']},ensure_ascii=False),flush=True)
    return item
pdfs=sorted((O/'02_PDF').glob('*.pdf'))
with ThreadPoolExecutor(max_workers=3) as pool:items=list(pool.map(render,pdfs))
(B/'internal/render_audit.json').write_text(json.dumps(items,ensure_ascii=False,indent=2),encoding='utf-8')
print('TOTAL',sum(i['pages'] for i in items))
