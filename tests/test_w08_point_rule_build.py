from pathlib import Path
import importlib.util
import pytest
P=Path(__file__).parents[1]/'tools'/'build_w08_point_rule.py'
spec=importlib.util.spec_from_file_location('builder',P); b=importlib.util.module_from_spec(spec);spec.loader.exec_module(b)
def test_allowlist_unique_and_complete_runs():
 assert len(b.ALLOWLIST)==len(set(b.ALLOWLIST))
 for ds in ('registered','controls'):
  run=[p for p in b.ALLOWLIST if f'/runs/{ds}/' in p]
  assert len(run)==3 and {Path(x).name for x in run}=={'manifest.json','status_ledger.json','public_projection.json'}
 assert 'poc/tests/point_rule_identity.test.js' in b.ALLOWLIST
 assert 'poc/deployment/w08/POINT_RULE_RUNBOOK.md' in b.ALLOWLIST
 ids=b.entries()
 manifest_source=Path(b.__file__).read_text(encoding='utf-8')
 assert 'test_w08_registered_fixture_has_detector_prediction_lineage[log]' in manifest_source
 assert 'test_w08_registered_fixture_has_detector_prediction_lineage[metric]' in manifest_source
def test_scanner_rejects_literal_secrets():
 for data in (b"password='synthetic-not-real-value'\n",b"def f(client_secret='synthetic-not-real-value'): pass\n",b"x={'api_key':'synthetic-not-real-value'}\n",b"# -----BEGIN PRIVATE KEY-----\n"):
  with pytest.raises(ValueError): b.scan('control.py',data)
def test_scanner_accepts_safe_env_lookup():
 b.scan('safe.py',b"import os\npassword=os.getenv('APP_PASSWORD')\n")
def test_source_entries_are_real_allowlisted_files():
 entries=b.entries()
 assert len(entries)==len(b.ALLOWLIST)
 assert all(isinstance(data,bytes) and data for _,data in entries)

def test_build_uses_explicit_new_output_and_manifest_identity(tmp_path,monkeypatch):
 monkeypatch.setattr(b,'ROOT',tmp_path)
 monkeypatch.setattr(b,'entries',lambda:[('safe.txt',b'payload')])
 output=tmp_path/'r2.zip'
 manifest=b.build(output)
 assert output.read_bytes()
 side=output.with_suffix('.manifest.json')
 assert side.is_file()
 import json
 parsed=json.loads(side.read_text(encoding='utf-8'))
 assert parsed['artifact']=='r2.zip'
 assert parsed['sha256']==b.sha(output.read_bytes())
 assert manifest==parsed
 with pytest.raises(FileExistsError): b.build(output)
