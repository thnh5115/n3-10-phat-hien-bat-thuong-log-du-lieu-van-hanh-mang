from pathlib import Path
import importlib.util
from urllib.error import HTTPError
from io import BytesIO

import pytest

spec = importlib.util.spec_from_file_location('w08_client', Path(__file__).resolve().parents[1] / 'tools' / 'w08_opensearch_client.py')
client = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client)

ROOT = Path(__file__).resolve().parents[1]
RUNNER = (ROOT / 'deployment' / 'phase2-opensearch.ps1').read_text(encoding='utf-8')
CLIENT = ROOT / 'tools' / 'w08_opensearch_client.py'


def test_runner_uses_tls_verified_client_and_not_certificate_as_client_identity():
    text = CLIENT.read_text(encoding='utf-8')
    assert 'ssl.create_default_context(cafile=' in text
    assert 'check_hostname' not in text or 'check_hostname = False' not in text
    assert '-Certificate (Get-Item $ca)' not in RUNNER


def test_start_persists_secret_and_config_without_duplicate_yaml_keys():
    assert 'if (-not (Test-Path $SecretFile))' in RUNNER
    assert "'admin.secret'" in RUNNER
    assert 'Set-UniqueYamlValues' in RUNNER
    assert 'AppendAllText' not in RUNNER


def test_verify_is_nondestructive_and_uses_real_bulk_client():
    assert 'n310-phase2-smoke' not in RUNNER
    assert 'w08_opensearch_client.py' in RUNNER
    assert 'cleanup' in RUNNER.lower()
    assert 'Remove-Item' not in RUNNER[RUNNER.index('  verify {'):RUNNER.index('  stop {')]


def test_stop_requires_owned_process_metadata_and_status_is_read_only():
    assert "ValidateSet('start','status','verify','stop','cleanup')" in RUNNER
    assert 'Get-CimInstance Win32_Process' in RUNNER
    assert 'CreationDate' in RUNNER
    assert 'owned' in RUNNER.lower()
    assert 'Remove-Item' not in RUNNER[RUNNER.index('  status {'):RUNNER.index('  verify {')]


def test_no_secret_value_is_emitted_or_index_cleanup_is_implicit():
    assert 'Write-Output $' not in RUNNER
    assert 'DELETE' not in RUNNER
    assert 'cleanup' in RUNNER.lower()


def test_runner_never_downloads_installs_or_rotates_secret():
    assert 'Invoke-WebRequest' not in RUNNER
    assert 'Expand-Archive' not in RUNNER
    assert 'Start-Process -FilePath $Launcher' in RUNNER
    assert 'opensearch-windows-install.bat' not in RUNNER
    assert 'WriteAllText($SecretFile' not in RUNNER


def test_runner_only_stops_exact_saved_java_identity():
    assert "creationDate=$proc.CreationDate.ToString('o')" in RUNNER
    assert '$proc.ExecutablePath -ne $Java' in RUNNER
    assert '$proc.CommandLine -ne $owned.commandLine' in RUNNER
    assert 'Stop-Process -Id $proc.ProcessId' in RUNNER


def test_foreign_index_never_overwritten_or_deleted(monkeypatch):
    calls = []
    def transport(method, path, body=None):
        calls.append((method, path))
        return {'index': client.INDEX, 'mappings': {'_meta': {'owner': 'someone-else'}}}
    monkeypatch.setattr(client, '_request', transport)
    with pytest.raises(ValueError, match='foreign'):
        client.run('ensure-index')
    with pytest.raises(ValueError, match='foreign'):
        client.run('cleanup')
    assert calls == [('GET', '/' + client.INDEX)] * 2


def test_existing_owned_index_readback_does_not_write(monkeypatch):
    calls = []
    def transport(method, path, body=None):
        calls.append((method, path))
        if path.endswith('/_doc/' + client.DOC_ID):
            return {'found': True, '_source': {'kind': 'synthetic-local', 'marker': client.MARKER}}
        return {client.INDEX: {'mappings': {'_meta': {'owner': client.OWNER}}}}
    monkeypatch.setattr(client, '_request', transport)
    assert client.run('ensure-index')[client.INDEX]['mappings']['_meta']['owner'] == client.OWNER
    assert client.run('read')['found'] is True
    assert all(method == 'GET' for method, _ in calls)


def test_missing_index_created_once_with_owner_marker(monkeypatch):
    calls = []
    def transport(method, path, body=None):
        calls.append((method, path, body))
        if method == 'GET':
            raise HTTPError('https://127.0.0.1:9200', 404, 'not found', {}, BytesIO())
        return {'acknowledged': True}
    monkeypatch.setattr(client, '_request', transport)
    assert client.run('ensure-index')['acknowledged'] is True
    assert calls[1][0] == 'PUT'
    assert calls[1][2]['mappings']['_meta']['owner'] == client.OWNER


def test_read_rejects_missing_document(monkeypatch):
    def transport(method, path, body=None):
        if path == '/' + client.INDEX:
            return {client.INDEX: {'mappings': {'_meta': {'owner': client.OWNER}}}}
        return {'found': False, '_source': {'marker': client.MARKER}}
    monkeypatch.setattr(client, '_request', transport)
    with pytest.raises(ValueError, match='missing'):
        client.run('read')


def test_opensearch_native_index_response_ownership(monkeypatch):
    monkeypatch.setattr(client, '_request', lambda *a: {client.INDEX: {'mappings': {'_meta': {'owner': client.OWNER}}}})
    assert client.run('ensure-index')


def test_put_refuses_foreign_document(monkeypatch):
    calls = []
    def transport(method, path, body=None):
        calls.append(method)
        if path == '/' + client.INDEX:
            return {client.INDEX: {'mappings': {'_meta': {'owner': client.OWNER}}}}
        return {'found': True, '_source': {'kind': 'other', 'marker': client.MARKER}}
    monkeypatch.setattr(client, '_request', transport)
    with pytest.raises(ValueError, match='foreign'):
        client.run('put')
    assert calls == ['GET', 'GET']


def test_client_disallows_redirects_that_could_expose_basic_auth():
    from urllib.request import Request
    with pytest.raises(ValueError, match='redirect'):
        client.NoRedirect().redirect_request(Request('https://127.0.0.1:9200/', headers={'Authorization': 'Basic secret'}),
                                              None, 302, 'Moved', {}, 'https://elsewhere.example/')


def test_endpoint_credentials_and_ca_fail_closed_without_network(tmp_path, monkeypatch):
    monkeypatch.setenv('N310_OPENSEARCH_URL', 'https://127.0.0.1:9200@attacker.example')
    monkeypatch.setenv('N310_OPENSEARCH_SECRET_FILE', str(tmp_path / 'missing'))
    monkeypatch.setenv('N310_OPENSEARCH_CA_FILE', str(tmp_path / 'missing-ca'))
    with pytest.raises(ValueError):
        client._request('GET', '/_cluster/health')
