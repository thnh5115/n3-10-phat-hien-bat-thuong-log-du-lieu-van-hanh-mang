"""Build and smoke-test the reviewed offline serving-only ZIP."""
from __future__ import annotations
import argparse, hashlib, json, os, shutil, subprocess, sys, time, urllib.error, urllib.request, zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
ALLOWLIST = (
    "poc/__init__.py", "poc/backend/__init__.py", "poc/backend/app.py",
    "poc/backend/fixtures/public_anomalies.json", "poc/backend/requirements.lock.txt",
    "poc/contracts/README.md", "poc/contracts/public_anomaly.schema.json",
    "poc/frontend/app.js", "poc/frontend/index.html", "poc/frontend/styles.css",
    "poc/ml/public/anomalies.json", "poc/README.md",
    "poc/tests/test_backend_api.py", "poc/tests/test_backend_security.py",
    "poc/tests/test_frontend_static.py", "poc/tests/test_qa_pre_fixture.py",
)

def sha(b): return hashlib.sha256(b).hexdigest()
def entries():
    result=[]
    for name in ALLOWLIST:
        p=ROOT/name
        if not p.is_file() or p.is_symlink(): raise ValueError(f"missing/unsafe: {name}")
        data=p.read_bytes()
        result.append((name,data))
    return result

def build(out):
    members=entries()
    out.parent.mkdir(parents=True,exist_ok=True)
    if out.exists(): out.unlink()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for name,data in members:
            info=zipfile.ZipInfo(name,(2026,12,8,0,0,0)); info.compress_type=zipfile.ZIP_DEFLATED
            info.external_attr=(0o100644 << 16); z.writestr(info,data)
    with zipfile.ZipFile(out) as z:
        names=z.namelist()
        if names != [n for n,_ in members]: raise RuntimeError('archive membership/order mismatch')
        if z.testzip() is not None: raise RuntimeError('CRC failure')
        for n,data in members:
            if z.read(n)!=data: raise RuntimeError(f'source mismatch: {n}')
    print(json.dumps({'artifact':str(out),'sha256':sha(out.read_bytes()),'bytes':out.stat().st_size,'members':[{'path':n,'bytes':len(b),'sha256':sha(b)} for n,b in members],'crc':'ok','source_equality':'ok'},indent=2))

def smoke(archive, dest):
    with zipfile.ZipFile(archive) as z:
        for n in z.namelist():
            p=PurePosixPath(n)
            if p.is_absolute() or '..' in p.parts: raise ValueError('unsafe archive path')
        z.extractall(dest)
    exe=ROOT/'poc/backend/.venv/Scripts/python.exe'
    if not exe.is_file(): raise RuntimeError(f'actual backend interpreter missing: {exe}')
    rel=['poc/tests/test_backend_api.py','poc/tests/test_backend_security.py','poc/tests/test_frontend_static.py','poc/tests/test_qa_pre_fixture.py']
    cmd=[str(exe),'-m','pytest',*rel,'-q']
    env=os.environ.copy(); env['PYTHONPATH']=str(dest)
    r=subprocess.run(cmd,cwd=dest,env=env,text=True,capture_output=True)
    print('EXTRACTED_TEST_COMMAND='+subprocess.list2cmdline(cmd)); print(r.stdout,end=''); print(r.stderr,end='',file=sys.stderr); print(f'EXTRACTED_TEST_EXIT={r.returncode}')
    if r.returncode: raise SystemExit(r.returncode)
    py=Path(sys.executable)
    # Use backend interpreter for the serving subprocess; archive extraction is the application root.
    port=18764
    start=[str(exe),'-m','poc.backend.app','--host','127.0.0.1','--port',str(port),'--public-artifact',str(dest/'poc/ml/public/anomalies.json')]
    for phase in ('start','restart'):
        kwargs={}
        if os.name=='nt':
            kwargs['creationflags']=subprocess.CREATE_NEW_PROCESS_GROUP
        proc=subprocess.Popen(start,cwd=dest,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,**kwargs)
        try:
            for _ in range(100):
                if proc.poll() is not None: raise RuntimeError(f'{phase} process exited {proc.returncode}: {proc.stdout.read()}')
                try:
                    with urllib.request.urlopen(f'http://127.0.0.1:{port}/health',timeout=.3) as resp:
                        health=json.load(resp)
                    with urllib.request.urlopen(f'http://127.0.0.1:{port}/anomalies?stream=log&limit=100',timeout=1) as resp: logs=json.load(resp)['items']
                    with urllib.request.urlopen(f'http://127.0.0.1:{port}/anomalies?stream=metric&limit=100',timeout=1) as resp: metrics=json.load(resp)['items']
                    break
                except (OSError,urllib.error.URLError): time.sleep(.1)
            else: raise RuntimeError(f'{phase} health timeout')
            assert health=={'status':'ok','mode':'synthetic-local'}
            assert len(logs)==4 and len(metrics)==7, (len(logs),len(metrics))
            print(f'{phase.upper()}_HTTP_OK health={health} log={len(logs)} metric={len(metrics)}')
        finally:
            proc.kill()
            try: out,_=proc.communicate(timeout=10)
            except subprocess.TimeoutExpired: raise RuntimeError(f'{phase} process remained after force-stop')
            print(f'{phase.upper()}_FORCE_STOP_EXIT={proc.returncode}; graceful child exit is not certified')
    print(f'EXTRACTION={dest}')

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--build',action='store_true'); ap.add_argument('--smoke',action='store_true'); ap.add_argument('--archive',type=Path); ap.add_argument('--extract-to',type=Path)
    a=ap.parse_args(); out=a.archive or ROOT/'poc/dist/n3.10-serving-synthetic-local.zip'
    if a.build: build(out)
    if a.smoke:
        dest=a.extract_to or ROOT/'poc/dist/extracted-smoke'
        if dest.exists(): shutil.rmtree(dest)
        smoke(out.resolve(),dest.resolve())
    if not a.build and not a.smoke: ap.error('choose --build and/or --smoke')
if __name__=='__main__': main()
