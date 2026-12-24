"""Deterministic allowlisted engineering-preview package builder (not a release)."""
from __future__ import annotations
import ast, hashlib, json, os, re, stat, subprocess, sys, tempfile, zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
ALLOWLIST = (
    'poc/__init__.py', 'poc/backend/__init__.py', 'poc/backend/app.py', 'poc/backend/w08.py',
    'poc/backend/fixtures/public_anomalies.json', 'poc/backend/real_public.py', 'poc/backend/requirements.lock.txt',
    'poc/contracts/README.md', 'poc/contracts/ingestion_record.schema.json',
    'poc/contracts/phase2_public_anomalies.md', 'poc/contracts/phase2_public_anomalies.schema.json',
    'poc/contracts/public_anomaly.schema.json', 'poc/contracts/w08-local-v1.md',
    'poc/frontend/app.js', 'poc/frontend/index.html', 'poc/frontend/styles.css',
    'poc/ingestion/__init__.py', 'poc/ingestion/pipeline.py', 'poc/ingestion/w08_fixture.py', 'poc/ingestion/README.md',
    'poc/storage/__init__.py', 'poc/storage/mappings_anomalies.json', 'poc/storage/mappings_logs.json',
    'poc/storage/mappings_metrics.json', 'poc/storage/mappings_phase2-public.json', 'poc/storage/opensearch.py', 'poc/storage/query.py',
    'poc/fixtures/w08/logs.jsonl', 'poc/fixtures/w08/metrics.jsonl',
    'poc/data_registry/loghub_LICENSE.txt', 'poc/data_registry/nab_LICENSE.txt', 'poc/data_registry/registry.json',
    'poc/deployment/w08/PREVIEW_RUNBOOK.md',
    'poc/tests/test_w08_backend_explorer.py', 'poc/tests/test_w08_frontend_explorers.py',
    'poc/tests/test_w08_storage_fixture.py', 'poc/tests/test_w08_storage_batch.py',
    'poc/tests/test_w08_storage_reader.py', 'poc/tests/test_ingestion_pipeline.py',
    'poc/tests/test_storage_opensearch.py', 'poc/tests/test_frontend_static.py',
)
PEM = re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----', re.I)
TEXT_CREDENTIAL = re.compile(rb'''(?i)["']?(?:password|passwd|api[_-]?key|access[_-]?token|client_secret)["']?\s*[:=]\s*["'][^"'\r\n]{6,}["']''')
CREDENTIAL = re.compile(r'^(?:password|passwd|api_?key|access_?token|client_secret)$', re.I)

def _name(n):
    if isinstance(n, ast.Name): return n.id
    if isinstance(n, ast.Attribute): return n.attr
    return None

def _env_expr(v):
    if isinstance(v, ast.Constant) and v.value is None: return True
    if isinstance(v, ast.Subscript) and isinstance(v.value, ast.Attribute):
        return isinstance(v.value.value, ast.Name) and v.value.value.id == 'os' and v.value.attr == 'environ' and isinstance(v.slice, ast.Constant) and isinstance(v.slice.value, str)
    if not isinstance(v, ast.Call): return False
    f=v.func
    getenv=isinstance(f,ast.Attribute) and f.attr=='getenv' and isinstance(f.value,ast.Name) and f.value.id=='os'
    get_env=isinstance(f,ast.Attribute) and f.attr=='get' and (isinstance(f.value,ast.Name) and f.value.id=='environ' or isinstance(f.value,ast.Attribute) and f.value.attr=='environ' and isinstance(f.value.value,ast.Name) and f.value.value.id=='os')
    if not(getenv or get_env) or not v.args or len(v.args)>2 or any(k.arg!='default' for k in v.keywords): return False
    if len(v.args)==2 and v.keywords: return False
    if not isinstance(v.args[0],ast.Constant) or not isinstance(v.args[0].value,str): return False
    defaults=v.args[1:]+[k.value for k in v.keywords]
    return all(isinstance(x,ast.Constant) and x.value is None for x in defaults)

def scan_source(name, data):
    if PEM.search(data): raise ValueError(f'private-key marker rejected: {name}')
    if not name.endswith('.py'):
        if TEXT_CREDENTIAL.search(data): raise ValueError(f'text credential literal rejected: {name}')
        return
    tree=ast.parse(data,filename=name)
    for n in ast.walk(tree):
        pairs=[]
        if isinstance(n,ast.Assign): pairs=[(_name(t),n.value) for t in n.targets]
        elif isinstance(n,ast.AnnAssign): pairs=[(_name(n.target),n.value)]
        elif isinstance(n,ast.NamedExpr): pairs=[(_name(n.target),n.value)]
        elif isinstance(n,ast.Call): pairs=[(k.arg,k.value) for k in n.keywords]
        elif isinstance(n,ast.Dict): pairs=[(k.value,v) for k,v in zip(n.keys,n.values) if isinstance(k,ast.Constant)]
        elif isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):
            a=n.args.posonlyargs+n.args.args
            pairs=[(x.arg,v) for x,v in zip(a[len(a)-len(n.args.defaults):],n.args.defaults)]
            pairs += [(x.arg,v) for x,v in zip(n.args.kwonlyargs,n.args.kw_defaults) if v is not None]
        for key,val in pairs:
            if isinstance(key,str) and CREDENTIAL.fullmatch(key.replace('-','_')) and not _env_expr(val): raise ValueError(f'unproven credential value: {name}')

def sha(b): return hashlib.sha256(b).hexdigest()
def source_entries():
    out=[]
    if len(ALLOWLIST)!=len(set(ALLOWLIST)): raise ValueError('duplicate allowlist path')
    for name in ALLOWLIST:
        p=ROOT/name
        if p.is_symlink() or not p.is_file(): raise ValueError(f'missing/unsafe source: {name}')
        b=p.read_bytes(); scan_source(name,b); out.append((name,b))
    return out

def _verify_archive(path, entries):
    with zipfile.ZipFile(path) as z:
        names=z.namelist()
        if names!=[n for n,_ in entries] or len(names)!=len(set(names)): raise ValueError('archive members mismatch/duplicate')
        if z.testzip() is not None: raise ValueError('ZIP CRC failure')
        for n,b in entries:
            p=PurePosixPath(n)
            if p.is_absolute() or '..' in p.parts or stat.S_ISLNK(z.getinfo(n).external_attr>>16): raise ValueError(f'unsafe ZIP path/member {n}')
            if z.read(n)!=b: raise ValueError(f'source byte mismatch: {n}')
def build(path):
    entries=source_entries()
    if path.exists() and path.is_symlink(): raise ValueError('output symlink rejected')
    path.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for n,b in entries:
            info=zipfile.ZipInfo(n,(2020,1,1,0,0,0)); info.compress_type=zipfile.ZIP_DEFLATED; info.create_system=3; info.external_attr=(stat.S_IFREG|0o644)<<16
            z.writestr(info,b)
    _verify_archive(path,entries)
    return entries

def write_manifest(path, entries):
    obj={'format':'N3.10 W08 engineering preview — NOT release','artifact':path.name,'sha256':sha(path.read_bytes()),'bytes':path.stat().st_size,'member_count':len(entries),'members':[{'path':n,'bytes':len(b),'sha256':sha(b)} for n,b in entries], 'scope':'local synthetic explorer engineering preview only; High same-input detector E2E remains OPEN/FAIL; not full W08 PASS or release', 'excluded':['private evaluator/labels','raw public datasets and derived real-model predictions','models','secrets','environments','historical reports/backups/archives','OpenSearch binaries'], 'excluded_tests':{'names':['test_public_real_anomalies_full_traversal_without_joining_measurements','test_validated_duplicate_real_hits_are_rejected'],'reason':'both require the deliberately excluded PUBLIC_REAL anomalies.json derived prediction export; first traverses its 208 records, second loads its first record to inject a duplicate. Synthetic default explorer and independently injected generic reader corruption tests remain selected; no PUBLIC_REAL integration coverage is claimed.'},'integrity':'exact allowlist, deterministic ordering/timestamps/modes, duplicate/traversal/symlink/CRC/source byte and SHA checks; bounded AST+text secret scanner; not universal DLP'}
    side=path.with_suffix('.manifest.json'); side.write_text(json.dumps(obj,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    parsed=json.loads(side.read_text(encoding='utf-8'))
    if parsed!=obj: raise ValueError('manifest JSON roundtrip mismatch')
    return parsed

def verify_extracted(path, entries):
    with tempfile.TemporaryDirectory(prefix='n310-w08-preview-') as td:
        root=Path(td)
        with zipfile.ZipFile(path) as z: z.extractall(root)
        for n,b in entries:
            if (root/n).read_bytes()!=b: raise ValueError(f'extracted byte mismatch: {n}')
        env=os.environ.copy(); env['PYTHONDONTWRITEBYTECODE']='1'; env['PYTHONPATH']=str(root)
        code='import pathlib,sys; root=pathlib.Path.cwd().resolve(); files=list(root.rglob("*.py")); [compile(p.read_bytes(),str(p),"exec") for p in files]; import poc.backend.app as a; assert pathlib.Path(a.__file__).resolve().is_relative_to(root); from fastapi.testclient import TestClient; c=TestClient(a.create_app()); assert c.get("/health").json()=={"status":"ok","mode":"synthetic-local"}; assert c.get("/api/w08/logs").status_code==200 and c.get("/api/w08/metrics").status_code==200; assert c.get("/").status_code==200; print("extracted-smoke",len(files),a.__file__)'
        r=subprocess.run([sys.executable,'-B','-c',code],cwd=root,env=env,text=True,capture_output=True)
        print('EXTRACTED_SMOKE_EXIT',r.returncode,r.stdout.strip(),r.stderr.strip())
        if r.returncode: raise RuntimeError('extracted smoke failed')
        tests=[n for n,_ in entries if n.startswith('poc/tests/')]
        cmd=[str(ROOT/'.w08-envs/backend/Scripts/python.exe'),'-B','-m','pytest','-q',*tests,'-k','not test_public_real_anomalies_full_traversal_without_joining_measurements and not test_validated_duplicate_real_hits_are_rejected']
        r=subprocess.run(cmd,cwd=root,env=env,text=True,capture_output=True)
        print('EXTRACTED_TEST_COMMAND',cmd); print(r.stdout.strip()); print(r.stderr.strip()); print('EXTRACTED_TEST_EXIT',r.returncode)
        if r.returncode: raise RuntimeError('portable extracted suite failed')

def main():
    path=ROOT/'poc/dist/n3.10-w08-local-explorer-preview.zip'
    entries=build(path)
    verify_extracted(path,entries)
    manifest=write_manifest(path,entries)
    print(json.dumps({'artifact':str(path),'sha256':manifest['sha256'],'bytes':manifest['bytes'],'members':manifest['member_count'],'manifest':str(path.with_suffix('.manifest.json'))},indent=2))
if __name__=='__main__': main()
