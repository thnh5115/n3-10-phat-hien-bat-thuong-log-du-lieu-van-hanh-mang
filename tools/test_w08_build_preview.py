"""Adversarial controls for the W08 preview allowlist/scanner/serializer."""
import importlib.util
from pathlib import Path
import zipfile
import pytest

spec=importlib.util.spec_from_file_location('w08_preview_builder',Path(__file__).with_name('w08_build_preview.py'))
b=importlib.util.module_from_spec(spec); spec.loader.exec_module(b)

@pytest.mark.parametrize('src',["password='marker-secret-123'", "connect(password='marker-secret-123')", "client_secret=os.getenv('X','marker-secret-123')", "api_key=f'key-{x}'", "x={'access_token':'marker-secret-123'}"])
def test_reject_literal_secrets_ast(src):
    with pytest.raises(ValueError): b.scan_source('sample.py',src.encode())

@pytest.mark.parametrize('src',["password=os.environ.get('X')", "password=os.environ['X']", "password=None", "def f(password=None): pass"])
def test_accept_empty_or_env_reference(src): b.scan_source('sample.py',src.encode())

def test_private_key_marker_negative_control():
    with pytest.raises(ValueError): b.scan_source('sample.txt',b'-----BEGIN PRIVATE KEY-----\nmarker only\n')

def test_non_python_secret_negative_control():
    with pytest.raises(ValueError): b.scan_source('sample.json',b'{"client_secret":"marker-secret-123"}')

def test_source_allowlist_and_deterministic_archive(tmp_path):
    entries=b.source_entries(); assert len(entries)==len(b.ALLOWLIST)==len(set(b.ALLOWLIST))
    one=tmp_path/'one.zip'; two=tmp_path/'two.zip'
    b.build(one); b.build(two)
    assert one.read_bytes()==two.read_bytes()
    with zipfile.ZipFile(one) as z: assert z.namelist()==list(b.ALLOWLIST) and z.testzip() is None

def test_manifest_roundtrip_declares_high_open_and_test_deselections(tmp_path):
    archive=tmp_path/'preview.zip'; archive.write_bytes(b'fixture archive bytes')
    m=b.write_manifest(archive,[('safe.txt',b'safe')])
    assert m['scope'].find('OPEN/FAIL')>=0
    assert len(m['excluded_tests']['names'])==2
    assert 'PUBLIC_REAL anomalies.json' in m['excluded_tests']['reason']
