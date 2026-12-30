"""Synthetic bounded B v2 tests, no historical fixture edits."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
import pytest

from poc.backend.log_rules_v2 import analyze, summary, RuleConfig, VERSION
from poc.backend.app import create_app
from poc.storage.custom_intake import SqliteCustomStore

def rows(levels, times=None, **extra):
    return [dict(stream='log', record_id=f'{i:064x}', source_id='test', source_kind='SYNTHETIC',
                 service='api', host='h1', severity=level, message_redacted='normal heartbeat',
                 source_locator=f'line:{i}', timezone_status='explicit',
                 event_time=(datetime(2026, 12, 30, tzinfo=timezone.utc) + timedelta(seconds=(times or list(range(len(levels))))[i])).isoformat(), **extra)
            for i, level in enumerate(levels)]

def ids(item):
    return {a['rule_id'] for a in item['alerts']}

def test_content_and_service_scope_do_not_modify_v1():
    data = rows(['INFO', 'WARN', 'error', 'FATAL'])
    data[0]['message_redacted'] = 'Connection refused token=[REDACTED]'
    data[1].update(service='auth-service', message_redacted='Login failed')
    data[2]['message_redacted'] = 'Login failed'
    out = analyze(data)
    assert 'content-error' in ids(out['items'][0])
    assert 'auth-failure' in ids(out['items'][1])
    assert out['items'][0]['v1']['flagged'] is False
    assert out['items'][2]['flagged'] is None
    assert out['items'][2]['v1']['reason'] == 'unknown-severity'
    assert out['items'][3]['v1']['flagged'] is None

@pytest.mark.parametrize('last,expected', [(299, True), (300, False), (301, False)])
def test_left_open_window_boundary(last, expected):
    out = analyze(rows(['ERROR'] * 3, [0, 1, last]))
    assert ('failure-count' in ids(out['items'][-1])) is expected
    assert ('failure-streak' in ids(out['items'][-1])) is expected

def test_ratio_min_samples_and_equality():
    config = RuleConfig(error_ratio=0.6)
    out = analyze(rows(['ERROR', 'ERROR', 'INFO', 'WARN', 'ERROR']), config)
    assert not any('error-ratio' in ids(i) for i in out['items'][:4])
    assert 'error-ratio' in ids(out['items'][4])
    assert 'failure-streak' not in ids(out['items'][4])
    assert 'error-ratio' not in ids(analyze(rows(['ERROR', 'ERROR', 'INFO', 'WARN', 'INFO']), config)['items'][4])

@pytest.mark.parametrize('field,value', [('source_id','other'), ('host','h2'), ('service','auth'), ('source_kind','PUBLIC_REAL')])
def test_groups_never_mix(field, value):
    data = rows(['ERROR'] * 3)
    data[2][field] = value
    assert not any('failure-count' in ids(i) for i in analyze(data)['items'])

def test_out_of_order_duplicate_and_streak_reset():
    data = rows(['ERROR', 'INFO', 'ERROR', 'ERROR'])
    expected = analyze(data)
    out = analyze(list(reversed(data)) + [data[0]])
    assert out['items'] == expected['items'] and out['duplicates'] == 1
    assert 'failure-streak' not in ids(out['items'][-1])
    with pytest.raises(ValueError, match='conflicting'):
        analyze(data + [data[0] | {'severity': 'INFO'}])

@pytest.mark.parametrize('time', [None, 'bad', '2026-12-30T00:00:00', '0001-01-01T00:00:00+00:00'])
def test_missing_invalid_naive_extreme_time_is_partial(time):
    data = rows(['ERROR'])
    data[0]['event_time'] = time
    out = analyze(data)['items'][0]
    assert out['flagged'] is True and out['status'] == 'partial'
    assert 'window:unknown-or-invalid-timezone' in out['unavailable']
    assert ids(out) == {'severity'}

def test_missing_entity_and_unknown_severity_no_false_normal():
    data = rows(['error'])
    data[0].update(service=None, host=None)
    item = analyze(data)['items'][0]
    assert item['flagged'] is None
    assert 'window:missing-source-or-entity' in item['unavailable']

def test_alert_evidence_bounds_and_equal_timestamp_order():
    data = rows(['ERROR'] * 60, [0] * 60)
    out = analyze(data)
    assert analyze(list(reversed(data))) == out
    assert summary(out)['alerts_truncated'] is True
    assert len(summary(out)['alerts']) == 50
    for item in out['items']:
        for alert in item['alerts']:
            assert alert['rule_version'] == VERSION and len(alert['evidence']) <= 5
            assert all('source_locator' in e for e in alert['evidence'])

def test_limits_configuration_empty_and_complete_normal():
    with pytest.raises(ValueError):
        analyze(rows(['INFO']), replace(RuleConfig(), window_seconds=0))
    with pytest.raises(ValueError):
        analyze(rows(['INFO']), replace(RuleConfig(), error_ratio=float('nan')))
    with pytest.raises(ValueError):
        analyze([{}] * 5001)
    assert analyze([])['input'] == 0
    normal = analyze(rows(['INFO'] * 5))
    assert normal['items'][4]['flagged'] is False
    assert normal['items'][0]['flagged'] is None  # ratio warmup

def test_upload_and_source_api_v1_v2_and_redaction():
    root = Path(__file__).resolve().parents[1]
    with TemporaryDirectory(prefix='test-b-v2-', dir=root) as folder:
        with TestClient(create_app(custom_intake=True, custom_store=SqliteCustomStore(Path(folder)))) as client:
            raw = [dict(timestamp=f'2026-12-30T00:00:0{i}+00:00', severity='INFO', service='auth',
                        message='Login failed token=DoNotLeak') for i in range(5)]
            response = client.post('/api/custom-intake/v1/uploads', json=dict(filename='test.jsonl',
                format='jsonl',stream='log',source_id='new-source',source_kind='SYNTHETIC',
                content='\n'.join(json.dumps(r) for r in raw)))
            assert response.status_code == 200, response.text
            assert 'DoNotLeak' not in response.text
            body = response.json()
            assert body['rule_summary']['flagged'] == 0
            assert body['rule_v2_summary']['flagged'] == 5
            source = client.get('/api/custom-intake/v1/rules-v2?source_id=new-source&limit=2').json()
            assert source['rule_v2_summary']['scope'] == 'source'
            assert source['total'] == 5 and source['has_more'] is True
            assert len(source['items']) == 2
            assert client.get('/api/custom-intake/v1/rules-v2?source_id=../bad').status_code == 422
            assert client.get('/api/custom-intake/v1/rules-v2?source_id=absent').json()['total'] == 0

def test_source_overflow_is_rejected_not_silently_truncated():
    class Store:
        def query(self, *args, **kwargs):
            return {'total': 5001, 'items': []}
    with TestClient(create_app(custom_intake=True, custom_store=Store())) as client:
        assert client.get('/api/custom-intake/v1/rules-v2?source_id=test').status_code == 422
