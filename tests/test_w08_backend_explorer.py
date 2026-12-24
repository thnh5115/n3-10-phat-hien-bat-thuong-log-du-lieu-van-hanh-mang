import json
from pathlib import Path
from fastapi.testclient import TestClient
from poc.backend.app import create_app, REAL_EXPORTS
from poc.ingestion.w08_fixture import load_fixture


def test_ingestion_and_explorer_paging_with_evidence():
    result = load_fixture()
    assert result['manifest']['log']['input'] >= 25
    assert result['manifest']['metric']['input'] >= 25
    assert result['manifest']['log']['input'] == sum(result['manifest']['log'][k] for k in ('accepted','quarantined','skipped','duplicates'))
    with TestClient(create_app()) as client:
        for route in ('logs', 'metrics'):
            first = client.get('/api/w08/' + route).json()
            assert first['contract_version'] == 'n310-w08-local-v1'
            assert first['data_mode'] == 'SYNTHETIC'
            assert first['total'] >= 25 and first['has_more'] and len(first['items']) == 20
            second = client.get('/api/w08/' + route, params={'cursor': first['next_cursor']}).json()
            assert not set(d['record_id'] for d in first['items']) & set(d['record_id'] for d in second['items'])
            record = first['items'][0]
            assert client.get('/api/w08/logs/' + record['record_id']).status_code == (200 if route == 'logs' else 404)
            evidence = client.get('/api/w08/evidence/' + record['evidence_ref']).json()
            assert evidence == {'available': True, 'reason': None, 'record': record}
        assert client.get('/api/w08/evidence/no-such-ref').status_code == 404
        assert client.get('/api/w08/evidence/..%2Fprivate').status_code in (404, 422)


def test_filters_unknown_time_gap_and_cursor_scope():
    with TestClient(create_app()) as client:
        docs = client.get('/api/w08/metrics', params={'limit': 100}).json()['items']
        assert any(d['value'] is None and 'missing-value' in d['quality_flags'] for d in docs)
        assert any(d['event_time'] is None and d['source_time'] and 'timestamp-without-timezone' in d['quality_flags'] for d in docs)
        assert all(d['unit'] == 'requests_per_second' for d in docs)
        first = client.get('/api/w08/logs', params={'limit': 1, 'source_id': 'w08-log'}).json()
        assert client.get('/api/w08/logs', params={'cursor': first['next_cursor'], 'source_id': 'other', 'limit': 1}).status_code == 422
        assert client.get('/api/w08/logs', params={'cursor': '!!'}).status_code == 422
        assert client.get('/api/w08/logs', params={'start': '2026-12-20T00:00:00'}).status_code == 422
        assert client.get('/api/w08/logs', params={'start': '2026-12-21T00:00:00Z', 'end': '2026-12-20T00:00:00Z'}).status_code == 422
        subset = client.get('/api/w08/metrics', params={'start': '2026-12-20T00:00:00Z', 'end': '2026-12-20T00:02:00Z'}).json()
        assert all(d['event_time'] is not None for d in subset['items'])
        assert subset['total'] == 2
        assert client.get('/api/w08/logs', params={'keyword': 'error'}).json()['total'] == 0
        assert client.get('/api/w08/logs', params={'keyword': 'synthetic'}).json()['total'] >= 25
        assert client.get('/api/w08/logs', params={'limit': 101}).status_code == 422


def test_anomaly_page_preserves_old_api_and_file_snapshot():
    with TestClient(create_app()) as client:
        old = client.get('/anomalies').json()
        page = client.get('/api/w08/anomalies', params={'limit': 1}).json()
        assert old == {'items': client.get('/anomalies').json()['items']}
        assert page['total'] >= len(page['items'])
        assert page['next_cursor']
        assert client.get('/api/w08/anomalies', params={'cursor': page['next_cursor'], 'limit': 1}).status_code == 200
        assert client.get('/api/w08/anomalies/' + page['items'][0]['unit_id']).status_code == 200
        ref = page['items'][0]['evidence_refs'][0]
        assert client.get('/api/w08/evidence/' + ref).json()['available'] is False



def test_public_real_anomalies_full_traversal_without_joining_measurements():
    path = REAL_EXPORTS / 'anomalies.json'
    with TestClient(create_app(path)) as client:
        collected = []
        cursor = None
        while True:
            response = client.get('/api/w08/anomalies', params={'limit': 37, **({'cursor': cursor} if cursor else {})})
            assert response.status_code == 200
            body = response.json()
            assert body['data_mode'] == 'PUBLIC_REAL'
            assert body['total'] == 208
            collected.extend(doc['unit_id'] for doc in body['items'])
            cursor = body['next_cursor']
            if not body['has_more']:
                assert cursor is None
                break
        assert len(collected) == len(set(collected)) == 208
        assert client.get('/api/w08/metrics').json()['data_mode'] == 'SYNTHETIC'


def test_query_backend_failure_never_falls_back_to_fixture():
    class Down:
        def query(self, **kwargs):
            raise RuntimeError('down')
    with TestClient(create_app(query_client=Down())) as client:
        for route in ('logs','metrics','anomalies'):
            assert client.get('/api/w08/' + route).status_code == 503
