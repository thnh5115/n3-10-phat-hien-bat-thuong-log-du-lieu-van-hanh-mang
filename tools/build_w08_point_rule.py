"""Build deterministic source-only W08 point-rule local preview."""
from __future__ import annotations
import ast, hashlib, json, os, re, stat, subprocess, sys, zipfile
from pathlib import Path, PurePosixPath
ROOT=Path(__file__).resolve().parents[2]
RUN='poc/reports/w08/point_rule/runs'
ALLOWLIST=tuple('''poc/__init__.py poc/backend/__init__.py poc/backend/app.py poc/backend/w08.py poc/backend/w08_point_rule.py
poc/backend/fixtures/public_anomalies.json poc/backend/real_public.py
poc/backend/requirements.lock.txt poc/deployment/w08/requirements-hashlocked.txt poc/deployment/w08/wheel-manifest.json
poc/contracts/README.md poc/contracts/ingestion_record.schema.json poc/contracts/phase2_public_anomalies.md poc/contracts/phase2_public_anomalies.schema.json poc/contracts/public_anomaly.schema.json poc/contracts/w08-local-v1.md poc/contracts/w08-point-rule-api.md poc/contracts/w08-point-rule-config.json poc/contracts/w08-point-rule-controls-config.json poc/contracts/w08-point-rule-schema.json
poc/frontend/app.js poc/frontend/index.html poc/frontend/point-rule.js poc/frontend/styles.css
poc/ingestion/__init__.py poc/ingestion/pipeline.py poc/ingestion/w08_fixture.py poc/ingestion/README.md
poc/storage/__init__.py poc/storage/mappings_anomalies.json poc/storage/mappings_logs.json poc/storage/mappings_metrics.json poc/storage/mappings_phase2-public.json poc/storage/opensearch.py poc/storage/query.py
poc/fixtures/w08/logs.jsonl poc/fixtures/w08/metrics.jsonl poc/fixtures/w08_point_controls/logs.jsonl poc/fixtures/w08_point_controls/metrics.jsonl
poc/data_registry/loghub_LICENSE.txt poc/data_registry/nab_LICENSE.txt poc/data_registry/registry.json
poc/reports/point_rule/consumer_manifest.json
'''.split())+tuple(f'{RUN}/{dataset}/{run}/{name}' for dataset,run in [('registered','cc65ce6e18b3b5908aec4d061c73b076d8d18e6783adeb11e792948f25ddc9b9'),('controls','7dcc6e4df67611bc1da7c72762922bfa142ef475c7165039b83cbcc1a296b9aa')] for name in ('manifest.json','status_ledger.json','public_projection.json'))+('poc/ml/__init__.py','poc/ml/w08_point_rule.py','poc/deployment/w08/POINT_RULE_RUNBOOK.md','poc/tests/test_w08_point_rule_qa_contract.py','poc/tests/test_w08_point_rule_backend.py','poc/tests/test_w08_point_rule_frontend.py','poc/tests/test_w08_point_rule_ml.py','poc/tests/point_rule_identity.test.js')
PEM=re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----',re.I)
CRED=re.compile(r'^(?:password|passwd|api_?key|access_?token|client_secret)$',re.I)
TEXT=re.compile(rb'''(?i)["']?(?:password|passwd|api[_-]?key|access[_-]?token|client_secret)["']?\s*[:=]\s*["'][^"'\r\n]{6,}["']''')
def sha(b):return hashlib.sha256(b).hexdigest()
def scan(name,b):
 sys.path.insert(0,str(ROOT/'poc/tools'))
 from w08_build_preview import scan_source
 scan_source(name,b)
def entries():
 if len(set(ALLOWLIST))!=len(ALLOWLIST):raise ValueError('duplicate allowlist')
 out=[]
 for n in ALLOWLIST:
  p=ROOT/n
  if p.is_symlink() or not p.is_file():raise ValueError('missing/unsafe '+n)
  b=p.read_bytes();scan(n,b);out.append((n,b))
 return out
def verify(path,es):
 with zipfile.ZipFile(path) as z:
  ns=z.namelist()
  if ns!=[n for n,b in es] or len(ns)!=len(set(ns)) or z.testzip() is not None:raise ValueError('archive structure/CRC')
  for n,b in es:
   q=PurePosixPath(n)
   if q.is_absolute() or '..' in q.parts or stat.S_ISLNK(z.getinfo(n).external_attr>>16) or z.read(n)!=b:raise ValueError('archive member invalid '+n)
def build(output=None):
 es=entries();path=Path(output) if output is not None else ROOT/'poc/dist/n3.10-w08-point-rule-local.zip';path=path.resolve();path.parent.mkdir(parents=True,exist_ok=True)
 side=path.with_suffix('.manifest.json')
 if path.exists() or path.is_symlink() or side.exists() or side.is_symlink():raise FileExistsError('refuse overwrite of artifact or manifest path')
 with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
  for n,b in es:
   i=zipfile.ZipInfo(n,(2020,1,1,0,0,0));i.compress_type=zipfile.ZIP_DEFLATED;i.create_system=3;i.external_attr=(stat.S_IFREG|0o644)<<16;z.writestr(i,b)
 verify(path,es)
 manifest={'format':'N3.10 W08 point-rule local preview; NOT release','artifact':path.name,'sha256':sha(path.read_bytes()),'bytes':path.stat().st_size,'member_count':len(es),'members':[{'path':n,'bytes':len(b),'sha256':sha(b)} for n,b in es],'scope':'synthetic registered rule-only default; controls opt-in only; no full W08/release claim','excluded':['private evaluator and labels','raw/public real datasets and derived real predictions','models','secrets','historical reports and archives','OpenSearch binaries','unrelated test suites'],'excluded_tests':{'names':['poc/tests/test_w08_qa_e2e_lineage.py::test_w08_registered_fixture_has_detector_prediction_lineage[log]','poc/tests/test_w08_qa_e2e_lineage.py::test_w08_registered_fixture_has_detector_prediction_lineage[metric]'],'reason':'These unchanged mandatory legacy detector expectations fail against the intentionally separate rule-only point recipe (0/4 log and 0/7 metric lineage); not selected or represented as PASS.'},'scanner':'AST credential assignment/call/dict checks plus non-Python literal/private-key markers; bounded detection, not universal DLP'}
 side=path.with_suffix('.manifest.json');side.write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8');assert json.loads(side.read_text(encoding='utf-8'))==manifest
 print(json.dumps({'artifact':str(path),'manifest':str(side),'sha256':manifest['sha256'],'bytes':manifest['bytes'],'members':len(es)},indent=2))
 return manifest
if __name__=='__main__':
 import argparse
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--output',type=Path,help='new ZIP destination; refuses existing ZIP (manifest is a sibling .manifest.json)')
 args=parser.parse_args()
 build(args.output)
