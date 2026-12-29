"""Source-workspace bounded demo launcher; preserves existing project-local data."""
import argparse
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from urllib.request import build_opener,ProxyHandler
from poc.storage.w08_snapshot import local_reader,NoRedirect
from poc.backend.schedule import state_root


def ready(check,seconds=120,*,clock=time.monotonic,sleep=time.sleep):
    deadline=clock()+seconds
    while True:
        try:check();return
        except Exception:
            if clock()>=deadline:raise RuntimeError('Readiness deadline exceeded') from None
            sleep(min(.5,max(0,deadline-clock())))


def _ps_exe():
    return shutil.which('pwsh') or shutil.which('powershell') or 'powershell.exe'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--state-root',required=True,type=Path)
    p.add_argument('--port',type=int,default=8002)
    p.add_argument('--duration',type=int,default=120)
    a=p.parse_args()
    if not 1<=a.port<=65535 or a.port in (9200,9600) or not 1<=a.duration<=3600:p.error('Invalid bounds')
    state=state_root(a.state_root)
    root=Path(__file__).resolve().parents[2]
    managed=root/'poc/.phase2-opensearch/opensearch.owned.json'
    runner=root/'poc/deployment/phase2-opensearch.ps1'
    if not runner.is_file():p.error('Configured source workspace required; no install performed')
    with socket.socket() as s:
        if s.connect_ex(('127.0.0.1',a.port))==0:p.error('App port occupied')
    owned=not managed.exists();started=False;app=None;identity=None;interrupted=False
    ps=_ps_exe()
    creationflags=getattr(subprocess,'CREATE_NEW_PROCESS_GROUP',0)
    def operation(action):
        subprocess.run([ps,'-NoProfile','-File',str(runner),action],cwd=root,stdin=subprocess.DEVNULL,check=True,timeout=65,creationflags=creationflags)
    try:
        operation('start');started=True
        identity=managed.read_bytes()
        ready(local_reader().read_fixture)
        subprocess.run([sys.executable,'-B','-m','poc.tools.run_w08_pipeline','--state-root',str(state/'live')],cwd=root,stdin=subprocess.DEVNULL,check=True,timeout=120,creationflags=creationflags)
        code="import runpy,threading,signal,sys;threading.Thread(target=lambda:(sys.stdin.readline(),signal.raise_signal(signal.SIGINT)),daemon=True).start();runpy.run_module('poc.backend.app',run_name='__main__')"
        app=subprocess.Popen([sys.executable,'-B','-c',code,'--host','127.0.0.1','--port',str(a.port),'--w08-opensearch','--point-rule-controls','--schedule-local','--schedule-lab','--custom-intake','--custom-storage','opensearch','--pipeline-state-root',str(state/'live'),'--schedule-state-root',str(state/'console')],cwd=root,stdin=subprocess.PIPE,creationflags=creationflags)
        def check():
            if app.poll() is not None:raise RuntimeError('App stopped')
            with build_opener(ProxyHandler({}),NoRedirect()).open(f'http://127.0.0.1:{a.port}/health',timeout=3) as r:
                data=json.load(r)
                if r.status!=200 or data.get('storage_backend')!='OPENSEARCH' or data.get('data_mode')!='SYNTHETIC':raise RuntimeError('App not ready')
        ready(check,30)
        print(f'Demo ready: http://127.0.0.1:{a.port}/ ; /schedule ; /intake ; bounded {a.duration}s',flush=True)
        stop_at=time.monotonic()+a.duration
        while time.monotonic()<stop_at:
            if app.poll() is not None:
                break
            time.sleep(min(0.25,max(0.0,stop_at-time.monotonic())))
    except KeyboardInterrupt:
        interrupted=True
    finally:
        if app is not None and app.poll() is None:
            try:app.communicate(input=b'stop\n',timeout=15)
            except (subprocess.TimeoutExpired,OSError):
                app.terminate()
                try:app.wait(timeout=10)
                except subprocess.TimeoutExpired:app.kill();app.wait(timeout=5)
        if owned and started:
            if managed.is_file():
                if managed.read_bytes()!=identity:raise RuntimeError('Managed node identity changed; refusing stop')
                operation('stop')
    if app is not None and app.returncode not in (0,None) and not interrupted:
        raise RuntimeError('App did not exit cleanly')


if __name__=='__main__':main()
