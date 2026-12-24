"""Deterministic, allowlisted source-only local package builder for Phase 2."""
from __future__ import annotations
import ast, hashlib, json, os, re, shutil, stat, subprocess, sys, tempfile, zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
ALLOWLIST = (
    'poc/__init__.py', 'poc/backend/__init__.py', 'poc/backend/app.py',
    'poc/backend/fixtures/public_anomalies.json', 'poc/backend/real_public.py', 'poc/backend/requirements.lock.txt',
    'poc/contracts/README.md', 'poc/contracts/ingestion_record.schema.json',
    'poc/contracts/phase2_public_anomalies.md', 'poc/contracts/phase2_public_anomalies.schema.json',
    'poc/contracts/public_anomaly.schema.json',
    'poc/frontend/app.js', 'poc/frontend/index.html', 'poc/frontend/styles.css',
    'poc/ingestion/__init__.py', 'poc/ingestion/pipeline.py', 'poc/ingestion/public_real.py', 'poc/ingestion/README.md',
    'poc/storage/__init__.py', 'poc/storage/mappings_anomalies.json', 'poc/storage/mappings_logs.json',
    'poc/storage/mappings_metrics.json', 'poc/storage/mappings_phase2-public.json', 'poc/storage/opensearch.py', 'poc/storage/query.py',
    'poc/data_registry/loghub_LICENSE.txt', 'poc/data_registry/nab_LICENSE.txt', 'poc/data_registry/registry.json',
    'poc/deployment/README-phase2-source.md',
    'poc/tests/test_backend_api.py', 'poc/tests/test_backend_security.py', 'poc/tests/test_frontend_static.py',
)
PEM = re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----', re.I)
TEXT_CREDENTIAL = re.compile(rb'(?i)["\']?(?:password|passwd|api[_-]?key|access[_-]?token|client_secret)["\']?\s*[:=]\s*["\'][^"\'\r\n]{6,}["\']')
TEXT_BARE_CREDENTIAL = re.compile(rb'(?i)\b(?:password|passwd|api[_-]?key|access[_-]?token|client_secret)\s*[:=]\s*[A-Za-z0-9_!@#$%^&*+=.-]{6,120}(?=\s|[,;}\]]|$)')
CREDENTIAL = re.compile(r'^(?:password|passwd|api_?key|access_?token|client_secret)$', re.I)


def _credential(name):
    return isinstance(name, str) and bool(CREDENTIAL.fullmatch(name.replace('-', '_')))


def _target_name(target):
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        return target.attr
    return None


def _safe_value(value):
    if isinstance(value, ast.Constant) and value.value is None:
        return True
    if isinstance(value, ast.Subscript) and isinstance(value.value, ast.Attribute):
        env = value.value
        return (isinstance(env.value, ast.Name) and env.value.id == 'os' and env.attr == 'environ'
                and isinstance(value.slice, ast.Constant) and isinstance(value.slice.value, str))
    if not isinstance(value, ast.Call):
        return False
    fn = value.func
    attr = isinstance(fn, ast.Attribute) and fn.attr == 'get'
    os_getenv = isinstance(fn, ast.Attribute) and fn.attr == 'getenv' and isinstance(fn.value, ast.Name) and fn.value.id == 'os'
    env_get = attr and (isinstance(fn.value, ast.Name) and fn.value.id == 'environ' or
                        isinstance(fn.value, ast.Attribute) and fn.value.attr == 'environ'
                        and isinstance(fn.value.value, ast.Name) and fn.value.value.id == 'os')
    if not (os_getenv or env_get) or not value.args or len(value.args) > 2 or len(value.keywords) > 1:
        return False
    if not (isinstance(value.args[0], ast.Constant) and isinstance(value.args[0].value, str)):
        return False
    if any(kw.arg != 'default' for kw in value.keywords) or (len(value.args) == 2 and value.keywords):
        return False
    defaults = value.args[1:] + [kw.value for kw in value.keywords]
    return all(isinstance(default, ast.Constant) and default.value is None for default in defaults)


def scan_source(name: str, data: bytes):
    if PEM.search(data):
        raise ValueError(f'PEM private-key marker rejected: {name}')
    if not name.endswith('.py'):
        if TEXT_CREDENTIAL.search(data) or TEXT_BARE_CREDENTIAL.search(data):
            raise ValueError(f'text credential literal rejected: {name}')
        return
    try:
        tree = ast.parse(data, filename=name)
    except (SyntaxError, ValueError) as exc:
        raise ValueError(f'invalid Python source: {name}') from exc
    for node in ast.walk(tree):
        values = []
        if isinstance(node, ast.Assign):
            values = [(_target_name(target), node.value) for target in node.targets]
        elif isinstance(node, ast.AnnAssign):
            values = [(_target_name(node.target), node.value)]
        elif isinstance(node, ast.NamedExpr):
            values = [(_target_name(node.target), node.value)]
        elif isinstance(node, ast.Call):
            values = [(kw.arg, kw.value) for kw in node.keywords]
        elif isinstance(node, ast.Dict):
            values = [(key.value, val) for key, val in zip(node.keys, node.values)
                      if isinstance(key, ast.Constant)]
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args.posonlyargs + node.args.args
            values = [(arg.arg, val) for arg, val in zip(args[len(args)-len(node.args.defaults):], node.args.defaults)]
            values += [(arg.arg, val) for arg, val in zip(node.args.kwonlyargs, node.args.kw_defaults) if val is not None]
        for key, value in values:
            if _credential(key) and not _safe_value(value):
                raise ValueError(f'credential value not proven environment-only: {name}')


def sha(data: bytes) -> str: return hashlib.sha256(data).hexdigest()
def source_entries():
    entries=[]
    for name in ALLOWLIST:
        p=ROOT / name
        if p.is_symlink() or not p.is_file(): raise ValueError(f'allowlisted source missing/unsafe: {name}')
        data=p.read_bytes()
        scan_source(name, data)
        entries.append((name,data))
    return entries

def build(out: Path):
    members=source_entries()
    if out.exists() and out.is_symlink(): raise ValueError('output may not be symlink')
    out.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for name,data in members:
            info=zipfile.ZipInfo(name,(2020,1,1,0,0,0)); info.compress_type=zipfile.ZIP_DEFLATED
            info.create_system=3; info.external_attr=(stat.S_IFREG|0o644)<<16
            z.writestr(info,data)
    with zipfile.ZipFile(out) as z:
        names=z.namelist()
        if names != list(ALLOWLIST) or len(names)!=len(set(names)): raise RuntimeError('archive allowlist/uniqueness mismatch')
        if z.testzip() is not None: raise RuntimeError('ZIP CRC failure')
        for name,data in members:
            if z.read(name)!=data: raise RuntimeError(f'source mismatch: {name}')
            p=PurePosixPath(name)
            if p.is_absolute() or '..' in p.parts: raise RuntimeError('unsafe archive path')
            mode=z.getinfo(name).external_attr >> 16
            if stat.S_ISLNK(mode): raise RuntimeError('symlink member')
    return members

def verify(out: Path):
    with tempfile.TemporaryDirectory(prefix='n310-source-') as td:
        dest=Path(td)
        with zipfile.ZipFile(out) as z: z.extractall(dest)
        # Compile only extracted source; pyc are directed outside the source tree.
        pycache=dest.parent/(dest.name+'-pycache'); pycache.mkdir()
        env=os.environ.copy(); env['PYTHONPYCACHEPREFIX']=str(pycache); env['PYTHONPATH']=str(dest)
        code='import pathlib,sys; root=pathlib.Path(sys.argv[1]); files=list(root.rglob("*.py")); [compile(p.read_bytes(),str(p),"exec") for p in files]; print("compiled",len(files),"extracted Python files")'
        r=subprocess.run([sys.executable,'-B','-c',code,str(dest)],cwd=dest,env=env,text=True,capture_output=True)
        print('COMPILE_EXIT',r.returncode,r.stdout.strip(),r.stderr.strip())
        if r.returncode: raise SystemExit(r.returncode)
        # TestClient smoke in isolated interpreter: assert imports originate from extraction.
        smoke="""import pathlib,sys
root=pathlib.Path.cwd().resolve()
import poc.backend.app as mod
assert pathlib.Path(mod.__file__).resolve().is_relative_to(root), mod.__file__
from fastapi.testclient import TestClient
c=TestClient(mod.create_app())
h=c.get('/health'); assert h.status_code==200 and h.json()=={'status':'ok','mode':'synthetic-local'}
for stream in ('log','metric'):
 r=c.get('/anomalies',params={'stream':stream,'limit':100}); assert r.status_code==200 and r.json()['items'],stream
 assert c.get('/anomalies/'+r.json()['items'][0]['unit_id']).status_code==200
print('TESTCLIENT_SMOKE_OK extracted_import='+mod.__file__)
"""
        r=subprocess.run([sys.executable,'-B','-c',smoke],cwd=dest,env=env,text=True,capture_output=True)
        print('SMOKE_EXIT',r.returncode,r.stdout.strip(),r.stderr.strip())
        if r.returncode: raise SystemExit(r.returncode)
        # Both ML-export cases require the intentionally excluded prediction JSON.
        # Every other packaged BE API/security/FE test must run on extraction.
        tests=['poc/tests/test_backend_api.py', 'poc/tests/test_backend_security.py',
               'poc/tests/test_frontend_static.py']
        excluded=('not test_ml_public_export_adapter_has_measured_synthetic_docs_without_private_fields '
                  'and not test_ml_public_export_rejects_private_fields_before_projection')
        r=subprocess.run([str(ROOT/'poc/backend/.venv/Scripts/python.exe'),'-B','-m','pytest','-q',*tests,
                          '-k',excluded],cwd=dest,env=env,text=True,capture_output=True)
        print('TEST_COMMAND',r.args); print(r.stdout.strip()); print(r.stderr.strip()); print('TEST_EXIT',r.returncode)
        if r.returncode: raise SystemExit(r.returncode)
        shutil.rmtree(pycache,ignore_errors=True)

def write_manifest(out: Path, entries):
    manifest={'format':'N3.10 phase2 source-local archive','artifact':str(out),'sha256':sha(out.read_bytes()),'bytes':out.stat().st_size,
      'member_count':len(entries),'members':[{'path':n,'bytes':len(b),'sha256':sha(b)} for n,b in entries],
      'excluded':'datasets, PUBLIC_REAL derived projection, ML models/predictions/reports, private evaluator/labels, environments, archives and OpenSearch binaries',
      'integrity':'allowlist exact; no duplicates/traversal/symlink; CRC and source-byte equality verified; secret-pattern scan applied'}
    sidecar=out.with_suffix('.manifest.json'); sidecar.write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
    if json.loads(sidecar.read_text(encoding='utf-8')) != manifest:
        raise RuntimeError('manifest JSON roundtrip failed')
    return manifest, sidecar

def main():
    out=ROOT/'poc/dist/n3.10-phase2-source-local.zip'
    entries=build(out)
    verify(out)
    manifest, sidecar=write_manifest(out, entries)
    print(json.dumps({'artifact':str(out),'sha256':manifest['sha256'],'bytes':manifest['bytes'],'member_count':len(entries),'manifest':str(sidecar)},indent=2))
if __name__=='__main__': main()
