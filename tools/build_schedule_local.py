"""Deterministic, strict allowlisted schedule source preview packager."""
from __future__ import annotations
import argparse, ast, hashlib, json, os, re, stat, tempfile, zipfile
from pathlib import Path, PurePosixPath

class PackageError(ValueError):
    """Unsafe or incomplete package input."""

# Paths relative to project root; no optional files and no broad tree scan.
ALLOWLIST = tuple('''
poc/__init__.py poc/backend/__init__.py poc/backend/app.py poc/backend/w08.py poc/backend/w08_point_rule.py poc/backend/schedule.py poc/backend/real_public.py poc/backend/requirements.lock.txt poc/backend/fixtures/public_anomalies.json
poc/contracts/README.md poc/contracts/ingestion_record.schema.json poc/contracts/phase2_public_anomalies.md poc/contracts/phase2_public_anomalies.schema.json poc/contracts/public_anomaly.schema.json poc/contracts/w08-local-v1.md poc/contracts/w08-point-rule-api.md poc/contracts/w08-point-rule-schema.json poc/contracts/w08-point-rule-config.json poc/contracts/w08-point-rule-controls-config.json poc/contracts/schedule-local-v1.md
poc/frontend/app.js poc/frontend/index.html poc/frontend/styles.css poc/frontend/schedule.html poc/frontend/schedule.js poc/frontend/schedule.css
poc/ingestion/__init__.py poc/ingestion/pipeline.py poc/ingestion/w08_fixture.py poc/ingestion/replay.py poc/storage/__init__.py poc/storage/mappings_anomalies.json poc/storage/mappings_logs.json poc/storage/mappings_metrics.json poc/storage/mappings_phase2-public.json poc/storage/opensearch.py poc/storage/query.py poc/ml/__init__.py poc/ml/w08_point_rule.py
poc/fixtures/w08/logs.jsonl poc/fixtures/w08/metrics.jsonl poc/fixtures/w08_point_controls/logs.jsonl poc/fixtures/w08_point_controls/metrics.jsonl
poc/deployment/w08/requirements-hashlocked.txt poc/deployment/w08/wheel-manifest.json poc/deployment/schedule/RUNBOOK.md
poc/tests/test_schedule_replay.py poc/tests/test_schedule_frontend.py poc/tests/schedule_ui.test.js poc/tests/test_backend_api.py poc/tests/test_backend_security.py poc/tests/test_ingestion_pipeline.py poc/tests/test_w08_point_rule_backend.py poc/tests/test_w08_point_rule_frontend.py poc/tests/test_w08_point_rule_ml.py poc/tests/test_w08_point_rule_qa_contract.py poc/tests/test_w08_storage_fixture.py poc/tests/test_w08_storage_reader.py poc/tests/point_rule_identity.test.js poc/tests/test_schedule_package.py
poc/tools/build_schedule_local.py poc/tools/w08_build_preview.py poc/tools/build_w08_point_rule.py
poc/frontend/point-rule.js poc/reports/w08/point_rule/runs/registered/cc65ce6e18b3b5908aec4d061c73b076d8d18e6783adeb11e792948f25ddc9b9/manifest.json poc/reports/w08/point_rule/runs/registered/cc65ce6e18b3b5908aec4d061c73b076d8d18e6783adeb11e792948f25ddc9b9/status_ledger.json poc/reports/w08/point_rule/runs/registered/cc65ce6e18b3b5908aec4d061c73b076d8d18e6783adeb11e792948f25ddc9b9/public_projection.json poc/reports/w08/point_rule/runs/controls/7dcc6e4df67611bc1da7c72762922bfa142ef475c7165039b83cbcc1a296b9aa/manifest.json poc/reports/w08/point_rule/runs/controls/7dcc6e4df67611bc1da7c72762922bfa142ef475c7165039b83cbcc1a296b9aa/status_ledger.json poc/reports/w08/point_rule/runs/controls/7dcc6e4df67611bc1da7c72762922bfa142ef475c7165039b83cbcc1a296b9aa/public_projection.json
'''.split())
TEST_ALLOWLIST = ('contracts/schedule-local-v1.md', 'backend/schedule.py')
PEM = re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----', re.I)
TEXT_SECRET = re.compile(rb'''(?i)["']?(?:password|passwd|api[_-]?key|access[_-]?token|client_secret)["']?\s*[:=]\s*["'][^"'\r\n]{6,}["']''')
CREDENTIAL = re.compile(r'^(?:password|passwd|api_?key|access_?token|client_secret)$', re.I)
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024

def _env(v):
    if isinstance(v, ast.Constant) and v.value is None: return True
    if isinstance(v, ast.Subscript) and isinstance(v.value, ast.Attribute):
        return isinstance(v.value.value, ast.Name) and v.value.value.id == 'os' and v.value.attr == 'environ' and isinstance(v.slice, ast.Constant) and isinstance(v.slice.value, str)
    if not isinstance(v, ast.Call) or not isinstance(v.func, ast.Attribute) or not v.args or not isinstance(v.args[0], ast.Constant) or not isinstance(v.args[0].value, str): return False
    f=v.func
    if isinstance(f.value, ast.Name) and f.value.id == 'os' and f.attr == 'getenv':
        return len(v.args) <= 2 and (len(v.args) < 2 or isinstance(v.args[1], ast.Constant) and v.args[1].value is None) and all(k.arg == 'default' and isinstance(k.value, ast.Constant) and k.value.value is None for k in v.keywords)
    if isinstance(f.value, ast.Attribute) and isinstance(f.value.value, ast.Name) and f.value.value.id == 'os' and f.value.attr == 'environ' and f.attr == 'get':
        return len(v.args) <= 2 and (len(v.args) < 2 or isinstance(v.args[1], ast.Constant) and v.args[1].value is None) and all(k.arg == 'default' and isinstance(k.value, ast.Constant) and k.value.value is None for k in v.keywords)
    return False

def _credential_target(target):
    if isinstance(target, ast.Name): return target.id
    if isinstance(target, ast.Attribute): return target.attr
    if isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant): return target.slice.value
    return None

def _protected_file_read(value):
    """Recognize only explicit operator credential-file reads, never literals."""
    if not isinstance(value, ast.Call) or value.args or value.keywords or not isinstance(value.func, ast.Attribute) or value.func.attr != 'strip':
        return False
    read = value.func.value
    if not isinstance(read, ast.Call) or read.args or not isinstance(read.func, ast.Attribute) or read.func.attr != 'read_text':
        return False
    if any(k.arg != 'encoding' or not isinstance(k.value, ast.Constant) or k.value.value not in ('utf8','utf-8') for k in read.keywords):
        return False
    base = read.func.value
    return ((isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name) and base.value.id == 'self' and base.attr == 'secret_file') or
            (isinstance(base, ast.BinOp) and isinstance(base.op, ast.Div) and isinstance(base.left, ast.Name) and base.left.id == 'state' and isinstance(base.right, ast.Constant) and base.right.value == 'admin.secret'))

def scan_source(name, data):
    if PEM.search(data): raise PackageError(f'private-key marker rejected: {name}')
    if not name.endswith('.py'):
        if TEXT_SECRET.search(data): raise PackageError(f'credential literal rejected: {name}')
        return
    tree=ast.parse(data, filename=name)
    for n in ast.walk(tree):
        pairs=[]
        if isinstance(n, ast.Assign):
            targets=[]
            def collect(t):
                if isinstance(t,(ast.Tuple,ast.List)):
                    for item in t.elts: collect(item)
                else: targets.append(t)
            for target in n.targets: collect(target)
            pairs=[(_credential_target(t),n.value) for t in targets]
        elif isinstance(n, ast.AnnAssign): pairs=[(_credential_target(n.target),n.value)]
        elif isinstance(n, ast.NamedExpr): pairs=[(_credential_target(n.target),n.value)]
        elif isinstance(n, (ast.FunctionDef,ast.AsyncFunctionDef,ast.Lambda)):
            args=n.args
            positional=list(args.posonlyargs)+list(args.args)
            pairs.extend((a.arg,v) for a,v in zip(positional[-len(args.defaults):] if args.defaults else (),args.defaults))
            pairs.extend((a.arg,v) for a,v in zip(args.kwonlyargs,args.kw_defaults) if v is not None)
        elif isinstance(n, ast.Call): pairs=[(k.arg,k.value) for k in n.keywords]
        elif isinstance(n, ast.Dict): pairs=[(k.value,v) for k,v in zip(n.keys,n.values) if isinstance(k,ast.Constant)]
        for key,val in pairs:
            if isinstance(key,str) and CREDENTIAL.fullmatch(key.replace('-','_')) and not (_env(val) or _protected_file_read(val)): raise PackageError(f'unproven credential value: {name}')

def _valid(name):
    p=PurePosixPath(name)
    if not name or name in ('.','..') or p.is_absolute() or '..' in p.parts or '\\' in name or ':' in name or re.match(r'^[A-Za-z]:',name) or str(p)!=name or any(part in ('','.','..') for part in name.split('/')): raise PackageError(f'unsafe member: {name!r}')

def _files(root, names):
    root=Path(root)
    if root.is_symlink() or root.is_junction(): raise PackageError('root symlink/reparse point rejected')
    root=root.resolve(strict=True)
    if any(n.casefold()=='package-manifest.json' for n in names): raise PackageError('reserved manifest member in source allowlist')
    canonical=[n.casefold() for n in names]
    if len(canonical)!=len(set(canonical)): raise PackageError('duplicate or canonical alias allowlist path')
    out=[]; total=0
    for n in names:
        _valid(n); p=root.joinpath(*PurePosixPath(n).parts); cur=root
        for part in PurePosixPath(n).parts:
            cur=cur/part
            if cur.is_symlink() or cur.is_junction(): raise PackageError(f'symlink/reparse component rejected: {n}')
        try: p=p.resolve(strict=True)
        except FileNotFoundError as e: raise PackageError(f'required source missing: {n}') from e
        if not p.is_relative_to(root) or not p.is_file(): raise PackageError(f'unsafe source: {n}')
        b=p.read_bytes()
        if len(b)>MAX_FILE_BYTES: raise PackageError(f'source too large: {n}')
        total+=len(b)
        if total>MAX_TOTAL_BYTES: raise PackageError('total source size exceeds limit')
        scan_source(n,b); out.append((n,b))
    return out

def build_archive(source_root, output, *, test_only=False):
    root=Path(source_root)
    if root.is_symlink() or root.is_junction(): raise PackageError('root symlink/reparse point rejected')
    root=root.resolve(strict=True); output=Path(output)
    if not output.parent.exists(): raise PackageError('output parent must already exist')
    parent=output.parent.resolve(strict=True)
    if output.name in ('','.','..') or output.name!=Path(output.name).name: raise PackageError('unsafe output filename')
    if not test_only and parent!=(root/'poc'/'dist').resolve(strict=True): raise PackageError('production output must be directly under source_root/poc/dist')
    files=_files(root,TEST_ALLOWLIST if test_only else ALLOWLIST)
    output=parent/output.name; side=Path(str(output)+'.manifest.json')
    if output.suffix.lower()!='.zip' or output.exists() or output.is_symlink() or side.exists() or side.is_symlink(): raise PackageError('new .zip and sidecar required; refusing overwrite')
    manifest={'format':'schedule-local-preview-v1','test_only':bool(test_only),'files':[{'path':n,'size':len(b),'sha256':hashlib.sha256(b).hexdigest()} for n,b in files]}
    payload=json.dumps(manifest,sort_keys=True,separators=(',',':')).encode()+b'\n'
    fd,tmpname=tempfile.mkstemp(prefix='.schedule-package-',suffix='.tmp',dir=parent); tmp_info=os.fstat(fd); os.close(fd); tmp=Path(tmpname)
    owned_archive=(tmp_info.st_dev,tmp_info.st_ino); owned_side=None; stmp=None
    try:
        with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
            for n,b in [*files,('PACKAGE-MANIFEST.json',payload)]:
                _valid(n); i=zipfile.ZipInfo(n,(2020,1,1,0,0,0)); i.compress_type=zipfile.ZIP_DEFLATED; i.create_system=3; i.external_attr=(stat.S_IFREG|0o644)<<16; z.writestr(i,b)
        with zipfile.ZipFile(tmp) as z:
            expected=[n for n,_ in files]+['PACKAGE-MANIFEST.json']
            if z.namelist()!=expected or len(set(z.namelist()))!=len(expected) or z.testzip() is not None: raise PackageError('ZIP member/CRC validation failed')
            for n,b in [*files,('PACKAGE-MANIFEST.json',payload)]:
                _valid(n)
                if stat.S_ISLNK(z.getinfo(n).external_attr>>16) or z.read(n)!=b: raise PackageError(f'ZIP byte mismatch: {n}')
            parsed=json.loads(z.read('PACKAGE-MANIFEST.json'))
            if parsed!=manifest: raise PackageError('manifest/archive validation failed')
            for row in parsed['files']:
                if hashlib.sha256(z.read(row['path'])).hexdigest()!=row['sha256']: raise PackageError('manifest source digest mismatch')
        archive_digest=hashlib.sha256(tmp.read_bytes()).hexdigest()
        side_payload=json.dumps({'archive_sha256':archive_digest,'source_manifest_sha256':hashlib.sha256(payload).hexdigest()},sort_keys=True,separators=(',',':')).encode()+bytes([10])
        tmp_info=tmp.lstat()
        if (tmp_info.st_dev,tmp_info.st_ino)!=owned_archive: raise PackageError('archive temporary identity changed')
        os.link(tmp,output)
        out_info=output.lstat()
        if not stat.S_ISREG(out_info.st_mode) or (out_info.st_dev,out_info.st_ino)!=owned_archive: raise FileExistsError('archive publication identity changed')
        fd,stmpname=tempfile.mkstemp(prefix='.schedule-manifest-',suffix='.tmp',dir=parent); side_info=os.fstat(fd); stmp=Path(stmpname)
        owned_side=(side_info.st_dev,side_info.st_ino)
        with os.fdopen(fd,'wb') as f: f.write(side_payload)
        os.link(stmp,side)
        side_info=side.lstat()
        if not stat.S_ISREG(side_info.st_mode) or (side_info.st_dev,side_info.st_ino)!=owned_side: raise PackageError('sidecar publication identity changed')
        if hashlib.sha256(output.read_bytes()).hexdigest()!=archive_digest: raise PackageError('published archive digest mismatch')
        if side.read_bytes()!=side_payload: raise PackageError('published sidecar bytes mismatch')
        verify_sidecar(output,side,payload)
    except Exception:
        # Fail closed: do not unlink by path after a race; published or temporary
        # names may now refer to a replacement. Leave them for operator review.
        raise
    for temporary,owned in ((tmp,owned_archive),(stmp,owned_side)):
        if temporary is None or owned is None: continue
        info=temporary.lstat()
        if stat.S_ISREG(info.st_mode) and (info.st_dev,info.st_ino)==owned:
            temporary.unlink()
    return {'archive':str(output),'members':len(files)+1,'sha256':archive_digest,'test_only':bool(test_only)}

def verify_sidecar(archive, sidecar, source_manifest):
    try:
        record=json.loads(Path(sidecar).read_bytes())
        with zipfile.ZipFile(archive) as z:
            embedded=z.read('PACKAGE-MANIFEST.json')
    except (OSError,ValueError,zipfile.BadZipFile,KeyError) as e: raise PackageError('sidecar or archive invalid') from e
    if embedded!=source_manifest or record!={'archive_sha256':hashlib.sha256(Path(archive).read_bytes()).hexdigest(),'source_manifest_sha256':hashlib.sha256(embedded).hexdigest()}: raise PackageError('sidecar digest mismatch')
    return True

def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__); ap.add_argument('--source',type=Path,required=True); ap.add_argument('--output',type=Path,required=True); ap.add_argument('--test-only',action='store_true'); ns=ap.parse_args(argv)
    try: print(json.dumps(build_archive(ns.source,ns.output,test_only=ns.test_only),sort_keys=True)); return 0
    except (PackageError,OSError,zipfile.BadZipFile) as e: ap.error(str(e))
if __name__=='__main__': raise SystemExit(main())
