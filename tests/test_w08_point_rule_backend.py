"""Independent consumer boundary tests over the published synthetic runs."""
import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from poc.backend.app import create_app
from poc.backend.w08_point_rule import load_run

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / 'poc/reports/w08/point_rule/runs'
RID = {'registered': 'cc65ce6e18b3b5908aec4d061c73b076d8d18e6783adeb11e792948f25ddc9b9',
       'controls': '7dcc6e4df67611bc1da7c72762922bfa142ef475c7165039b83cbcc1a296b9aa'}
BASE = '/api/w08/point-rule-v1'


def test_registered_zero_flags_is_covered_not_normality():
    with TestClient(create_app()) as client:
        response = client.get(BASE + '/anomalies')
        assert response.status_code == 200
        body = response.json()
        assert body['items'] == [] and body['total'] == 0
        assert body['coverage_verified'] is True and body['data_mode'] == 'SYNTHETIC'
        assert body['run_id'] == RID['registered']
        assert body['contract_version'] == 'n310-w08-point-rule-v1'
        assert body['has_more'] is False and body['next_cursor'] is None
        assert client.get('/anomalies').status_code == 200


def test_control_gate_and_evidence_isolation():
    with TestClient(create_app()) as client:
        assert client.get(BASE + '/anomalies?dataset=controls').status_code == 403
    with TestClient(create_app(point_rule_controls=True)) as client:
        r = client.get(BASE + '/anomalies?dataset=controls')
        assert r.status_code == 200
        items = r.json()['items']
        assert len(items) == r.json()['total'] == 5
        assert all(i['flagged'] is True for i in items)
        assert all(i['source_id'].startswith('w08-control-') for i in items)
        assert all('status' not in i and 'path' not in str(i) for i in items)
        item = items[0]
        assert client.get(BASE + '/anomalies/' + item['unit_id'] + '?dataset=controls').json() == item
        evidence = client.get(BASE + '/evidence/' + item['evidence_refs'][0] + '?dataset=controls').json()
        assert evidence['available'] is True and evidence['record']['source_id'] == item['source_id']
        assert client.get(BASE + '/evidence/' + item['evidence_refs'][0]).status_code == 404
        assert client.get(BASE + '/anomalies/' + item['unit_id']).status_code == 404


def test_cursor_binds_filters_and_time():
    with TestClient(create_app(point_rule_controls=True)) as client:
        url = BASE + '/anomalies?dataset=controls&stream=metric&limit=1'
        first = client.get(url).json()
        assert first['total'] == 3 and first['has_more']
        cursor = first['next_cursor']
        second = client.get(url + '&cursor=' + cursor).json()
        assert second['items'][0]['unit_id'] != first['items'][0]['unit_id']
        assert client.get(BASE + '/anomalies', params={'dataset': 'controls', 'cursor': cursor}).status_code == 400
        assert client.get(url, params={'cursor': 'corrupted'}).status_code == 400
        assert client.get(url, params={'cursor': 'a'}).status_code == 400
        assert client.get(BASE + '/anomalies?dataset=controls&limit=101').status_code == 422


def test_self_rehashed_semantic_corruption_fails_closed(tmp_path):
    source = RUNS / 'controls' / RID['controls']
    dest = tmp_path / 'controls' / RID['controls']
    dest.mkdir(parents=True)
    for name in ('manifest.json', 'status_ledger.json', 'public_projection.json'):
        (dest / name).write_bytes((source / name).read_bytes())
    ledger_path = dest / 'status_ledger.json'
    ledger = json.loads(ledger_path.read_bytes())
    ledger['rows'][0]['status'] = 'scored'
    ledger['rows'][0]['flagged'] = 1
    ledger_path.write_bytes(json.dumps(ledger).encode())
    manifest_path = dest / 'manifest.json'
    manifest = json.loads(manifest_path.read_bytes())
    manifest['ledger_sha256'] = hashlib.sha256(ledger_path.read_bytes()).hexdigest()
    manifest_path.write_bytes(json.dumps(manifest).encode())
    with pytest.raises(ValueError):
        load_run('controls', run_root=tmp_path)


def test_anchored_source_and_all_rows():
    for dataset, total, flagged in (('registered', 53, 0), ('controls', 11, 5)):
        result = load_run(dataset)
        assert result['counts']['total']['input'] == total
        assert result['counts']['total']['flagged'] == flagged
        assert len(result['items']) == flagged


def test_unavailable_anchor_returns_503_not_empty(monkeypatch):
    from poc.backend import w08_point_rule as adapter
    old = adapter.RUNS['registered']
    monkeypatch.setitem(adapter.RUNS, 'registered', (old[0], '0' * 64, *old[2:]))
    with TestClient(create_app()) as client:
        response = client.get(BASE + '/anomalies')
        assert response.status_code == 503
        assert 'C:' not in response.text and 'manifest' not in response.text


def test_unknown_time_excluded_by_aware_filter_and_preserved():
    with TestClient(create_app(point_rule_controls=True)) as client:
        all_items = client.get(BASE + '/anomalies?dataset=controls&stream=metric').json()['items']
        unknown = [i for i in all_items if i['event_time'] is None]
        assert unknown and all(i['source_time'] and i['timezone_status'] == 'unknown' for i in unknown)
        filtered = client.get(BASE + '/anomalies?dataset=controls&stream=metric&start=2020-01-01T00:00:00%2B00:00').json()
        assert filtered['total'] <= len(all_items)
        assert all(i['event_time'] is not None for i in filtered['items'])
        assert client.get(BASE + '/anomalies?dataset=controls&start=2020-01-01T00:00:00').status_code == 400


def test_rehashed_integer_boolean_rejected(tmp_path):
    source = RUNS / 'controls' / RID['controls']
    dest = tmp_path / 'controls' / RID['controls']
    dest.mkdir(parents=True)
    for name in ('manifest.json', 'status_ledger.json', 'public_projection.json'):
        (dest / name).write_bytes((source / name).read_bytes())
    public_path = dest / 'public_projection.json'
    public = json.loads(public_path.read_bytes())
    public['items'][0]['rule_component']['flagged'] = 1
    public_path.write_bytes(json.dumps(public).encode())
    manifest_path = dest / 'manifest.json'
    manifest = json.loads(manifest_path.read_bytes())
    manifest['public_sha256'] = hashlib.sha256(public_path.read_bytes()).hexdigest()
    manifest_path.write_bytes(json.dumps(manifest).encode())
    with pytest.raises(ValueError):
        load_run('controls', run_root=tmp_path)


def test_point_rule_static_script_allowlisted():
    with TestClient(create_app()) as client:
        result = client.get('/static/point-rule.js')
        assert result.status_code == 200
        assert result.headers['content-type'].startswith('application/javascript')
