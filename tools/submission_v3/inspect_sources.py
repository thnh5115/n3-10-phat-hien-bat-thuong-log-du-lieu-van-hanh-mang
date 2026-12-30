from pathlib import Path
from docx import Document
import json, hashlib, ast

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'poc/reports/submission_v3_20261228/internal'
OUT.mkdir(parents=True, exist_ok=True)
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()

inventory=[]
for p in (ROOT/'N3.10_FINAL/01_FINAL_DOCX').glob('*.docx'):
    d=Document(p)
    blocks=[]
    for i,el in enumerate(d.element.body):
        if el.tag.endswith('}p'):
            blocks.append(f'P{i} '+''.join(el.xpath('.//w:t/text()')))
        elif el.tag.endswith('}tbl'):
            for row in el.xpath('./w:tr'):
                blocks.append(' | '.join(' / '.join(''.join(pp.xpath('.//w:t/text()')) for pp in c.xpath('./w:p')) for c in row.xpath('./w:tc')))
    (OUT/(p.stem+'.txt')).write_text('\n'.join(blocks),encoding='utf-8')
    inventory.append({'path':str(p.relative_to(ROOT)), 'sha256':sha(p),'paragraphs':len(d.paragraphs),'tables':len(d.tables),
        'sections':len(d.sections),'pagebreaks':len(d.element.xpath('.//w:br[@w:type="page"]')),
        'styles':[(s.name,s.paragraph_format.page_break_before,s.paragraph_format.keep_with_next) for s in d.styles if s.type==1 and s.name.startswith('Heading')][:3]})
(OUT/'source_documents.json').write_text(json.dumps(inventory,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(inventory,ensure_ascii=False,indent=2))

modules=[]
for directory in ['backend','frontend','ingestion','storage','lab','ml/realdata','tools']:
    for p in (ROOT/'poc'/directory).glob('*'):
        if p.suffix not in {'.py','.js'} or p.name.startswith('test_'): continue
        text=p.read_text(encoding='utf-8-sig')
        item={'path':str(p.relative_to(ROOT)),'sha256':sha(p),'lines':len(text.splitlines())}
        if p.suffix=='.py':
            tree=ast.parse(text)
            item['functions']=[{'name':n.name,'line':n.lineno,'end':n.end_lineno,'doc':ast.get_docstring(n)} for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef))]
        modules.append(item)
(OUT/'source_code_inventory.json').write_text(json.dumps(modules,ensure_ascii=False,indent=2),encoding='utf-8')
print('CODE MODULES',len(modules))
