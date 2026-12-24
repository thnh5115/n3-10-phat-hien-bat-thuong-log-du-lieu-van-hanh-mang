"""HTTP contract and trust boundary for the local synthetic PoC."""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from poc.backend.app import create_app, choose_public_artifact


def test_cli_rejects_non_loopback_bind_and_private_artifact():
    import subprocess
    import sys
    for args in (['--host', '0.0.0.0'], ['--public-artifact', 'https://example.test/report.json']):
        process = subprocess.run([sys.executable, '-m', 'poc.backend.app', *args],
                                 capture_output=True, text=True, timeout=10)
        assert process.returncode == 2
        assert 'error:' in process.stderr


def test_selected_public_export_is_direct_json_child_only(tmp_path, monkeypatch):
    import poc.backend.app as backend
    monkeypatch.setattr(backend, 'PUBLIC_EXPORTS', tmp_path)
    public_file = tmp_path / 'public.json'
    public_file.write_bytes(backend.ARTIFACT.read_bytes())
    assert choose_public_artifact(str(public_file)) == public_file.resolve()
    with TestClient(create_app(choose_public_artifact(str(public_file)))) as client:
        assert client.get('/anomalies?stream=metric').json()['items'][0]['stream'] == 'metric'


def test_frontend_routes_are_allowlisted(tmp_path, monkeypatch):
    import poc.backend.app as backend
    monkeypatch.setattr(backend, 'FRONTEND', tmp_path)
    (tmp_path / 'index.html').write_text('<h1>synthetic test</h1>', encoding='utf-8')
    (tmp_path / 'app.js').write_text('console.log("ok")', encoding='utf-8')
    (tmp_path / 'private.json').write_text('{"label":true}', encoding='utf-8')
    with TestClient(create_app()) as client:
        assert client.get('/').status_code == 200
        assert client.get('/static/app.js').status_code == 200
        assert client.get('/static/private.json').status_code == 404
        assert client.get('/static/../private.json').status_code == 404


def test_ml_public_export_adapter_has_measured_synthetic_docs_without_private_fields():
    from poc.backend.app import PUBLIC_EXPORTS
    path = PUBLIC_EXPORTS / 'anomalies.json'
    source = json.loads(path.read_text(encoding='utf-8'))
    assert len(source['items']) == 24
    with TestClient(create_app(path)) as client:
        for stream in ('log', 'metric'):
            result = client.get('/anomalies', params={'stream': stream, 'limit': 100})
            assert result.status_code == 200
            assert result.json()['items']
            for item in result.json()['items']:
                assert item['stream'] == stream and item['flagged'] is True
                assert item['components']['iforest']['comparator'] == '>'
                assert item['components']['rule']['comparator'] == '>='
                assert item['canonical_complete'] is False
                assert 'evaluation' not in json.dumps(item).lower()
                assert client.get('/anomalies/' + item['unit_id']).json() == item


def test_health_and_bounded_stream_query():
    with TestClient(create_app()) as client:
        assert client.get('/health').json() == {'status': 'ok', 'mode': 'synthetic-local'}
        result = client.get('/anomalies', params={'stream': 'log', 'limit': 1})
        assert result.status_code == 200
        assert len(result.json()['items']) == 1
        assert result.json()['items'][0]['stream'] == 'log'


def test_public_artifact_selection_only_accepts_vetted_local_direct_child(tmp_path):
    import pytest
    from poc.backend.app import ARTIFACT
    assert choose_public_artifact(None) == ARTIFACT
    for forbidden in ('https://example.test/public.json', str(tmp_path / 'private.json'),
                      str(ARTIFACT.parent / '..' / '..' / 'ml' / 'private.json')):
        with pytest.raises(ValueError):
            choose_public_artifact(forbidden)
