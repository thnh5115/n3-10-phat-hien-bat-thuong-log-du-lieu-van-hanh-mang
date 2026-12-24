"""Builder-only scanner and package regression controls; no product files touched."""
import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('source_builder', Path(__file__).with_name('build_phase2_source.py'))
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


@pytest.mark.parametrize('source', [
    "password = 'literal-secret-123'",
    'client_secret="literal-secret-123"',
    "connect(password='literal-secret-123')",
    "config = {'api_key': 'literal-secret-123'}",
    "password = os.environ.get('N310_PASSWORD', 'literal-secret-123')",
    "password = os.environ['N310_PASSWORD'] or 'literal-secret-123'",
    "password = os.getenv('N310_PASSWORD', 'literal-secret-123')",
    "password = os.environ.get('N310_PASSWORD', fallback)",
    "password = f'secret-{user}'",
    "password = get_password()",
    "self.password = 'literal-secret-123'",
    "password: str = 'literal-secret-123'",
    "def connect(*, password='literal-secret-123'): pass",
])
def test_python_rejects_credential_literal_or_unproven_source(source):
    with pytest.raises(ValueError):
        builder.scan_source('poc/example.py', source.encode())


@pytest.mark.parametrize('source', [
    "password=os.environ.get('N310_OPENSEARCH_PASSWORD')",
    "password = os.environ.get('X', None)",
    "password = os.environ['X']",
    "password = os.getenv('X')",
    "password = environ.get('X', None)",
    "password = None",
    "password = os.environ.get('X', default=None)",
    "def connect(password=None): pass",
])
def test_python_allows_only_unset_or_environment_without_secret_default(source):
    builder.scan_source('poc/example.py', source.encode())


def test_real_pem_pattern_is_detected_without_embedding_private_key():
    pem = b'-----BEGIN ' + b'PRIVATE KEY-----\n' + b'AAAABBBB' + b'\n-----END PRIVATE KEY-----'
    with pytest.raises(ValueError):
        builder.scan_source('poc/example.txt', pem)


def test_nonpython_text_credential_literal_rejected():
    with pytest.raises(ValueError):
        builder.scan_source('poc/example.json', b'{"client_secret":"literal-secret-123"}')


def test_nonpython_yaml_credential_literal_rejected():
    with pytest.raises(ValueError):
        builder.scan_source('poc/example.yml', b'password: literal-secret-123\n')


def test_existing_allowlist_is_scannable():
    entries = builder.source_entries()
    assert len(entries) == len(builder.ALLOWLIST)
    assert {name for name, _ in entries} == set(builder.ALLOWLIST)


def test_sidecar_is_valid_json_with_matching_zip_digest(tmp_path):
    archive = tmp_path / 'source.zip'
    archive.write_bytes(b'zip-fixture-only')
    builder.write_manifest(archive, [('safe.txt', b'source-fixture-only')])
    manifest = json.loads(archive.with_suffix('.manifest.json').read_text(encoding='utf-8'))
    assert manifest['sha256'] == builder.sha(archive.read_bytes())
