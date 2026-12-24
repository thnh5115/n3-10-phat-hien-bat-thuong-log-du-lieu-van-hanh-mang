import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from poc.ingestion.public_real import convert_registry_source
from poc.backend.real_public import project_predictions
from poc.backend.app import choose_public_artifact, create_app

ROOT = Path(__file__).resolve().parents[1]


def test_real_registry_conversion_strips_bgl_alert_and_preserves_unknown_nab_unit(tmp_path):
    for source, count in [('bgl_2k', 2000), ('nab_speed_7578', 1127)]:
        result = convert_registry_source(source, ROOT)
        assert result.counts == {'input': count, 'accepted': count, 'quarantined': 0, 'skipped': 0, 'duplicates': 0}
        assert all(r['source_kind'] == 'PUBLIC_REAL' and 'label' not in r for r in result.records)
        assert len({r['record_id'] for r in result.records}) == count
        if source == 'bgl_2k':
            raw = (ROOT / 'datasets/bgl/BGL_2k.log').read_text(encoding='utf8').splitlines()
            assert all(r['message_redacted'] == line.split(' ', 9)[9] for r, line in zip(result.records, raw)
                       if 'password=' not in line and '@' not in line)
            assert all(r['timezone_status'] == 'explicit' for r in result.records)
        else:
            assert all(r['unit'] is None and r['timezone_status'] == 'unknown' and r['event_time'] is None for r in result.records)


def test_registry_integrity_fails_closed(tmp_path):
    with pytest.raises(ValueError):
        convert_registry_source('unknown', ROOT)
    with pytest.raises((ValueError, OSError)):
        convert_registry_source('bgl_2k', tmp_path)


def test_projection_real_holdout_contract_and_api(tmp_path, monkeypatch):
    import poc.backend.app as backend
    import poc.backend.real_public as real
    output = tmp_path / 'anomalies.json'
    summary = project_predictions(ROOT, output)
    assert summary['input'] == 547
    assert summary['flagged'] > 0
    docs = json.loads(output.read_text())
    assert docs['data_kind'] == 'PUBLIC_REAL'
    assert len(docs['items']) == summary['flagged']
    assert all(d['unit_kind'] == ('message' if d['stream'] == 'log' else 'metric_point') for d in docs['items'])
    assert all(set(d['components']) == {'baseline', 'iforest'} and d['flagged'] for d in docs['items'])
    assert 'label' not in output.read_text().lower()
    monkeypatch.setattr(backend, 'REAL_EXPORTS', tmp_path)
    with TestClient(create_app(choose_public_artifact(str(output)))) as client:
        assert client.get('/health').json()['data_mode'] == 'PUBLIC_REAL'
        items = client.get('/anomalies?limit=100').json()['items']
        assert items
        assert 'rule' not in items[0]['components']
        assert client.get('/anomalies/' + items[0]['unit_id']).json() == items[0]
    broken = docs.copy()
    broken['items'] = [dict(docs['items'][0], label=1)]
    output.write_text(json.dumps(broken))
    with pytest.raises(ValueError):
        create_app(output)
    monkeypatch.setattr(backend, 'REAL_EXPORTS', ROOT / 'public' / 'phase2')
    with pytest.raises(ValueError):
        choose_public_artifact(str(tmp_path / 'other.json'))


def test_query_mode_errors_are_503_not_empty_success():
    from poc.storage.opensearch import StorageError
    class DownReader:
        def query(self, *, stream=None, limit=20, unit_id=None):
            raise StorageError('unavailable')
    with TestClient(create_app(query_client=DownReader())) as client:
        assert client.get('/health').status_code == 503
        assert client.get('/anomalies').status_code == 503
        assert client.get('/anomalies/bgl_2k_1').status_code == 503


def test_offline_query_adapter_validates_hits_and_never_returns_empty_on_timeout():
    from poc.storage.opensearch import OpenSearchWriter, StorageError
    from poc.storage.query import PublicRealReader
    class Response:
        def __init__(self, payload):
            self.payload = payload
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def read(self, size):
            return self.payload
    requests = []
    def transport(request, **kwargs):
        requests.append(json.loads(request.data))
        return Response(json.dumps({'timed_out': True, 'hits': {'hits': []}}).encode())
    client = PublicRealReader(OpenSearchWriter('https://localhost:9200', transport=transport))
    with pytest.raises(StorageError):
        client.query(stream='log')
    assert requests[0]['query']['bool']['filter'] == [
        {'term': {'data_kind': 'PUBLIC_REAL'}}, {'term': {'flagged': True}}, {'term': {'stream': 'log'}}]


def test_projection_rejects_tampered_prediction_without_exposing_input(tmp_path):
    import poc.backend.real_public as real
    with pytest.raises(ValueError):
        real.validate_prediction({'label': 1}, 'bgl_2k', 'x' * 64)
