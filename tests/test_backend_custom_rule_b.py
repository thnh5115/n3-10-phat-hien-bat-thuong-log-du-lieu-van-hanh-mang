"""Upload B-rule integration; isolated synthetic data, no frozen output changes."""
import csv
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from fastapi.testclient import TestClient

from poc.backend.app import create_app
from poc.ml.w08_point_rule import score
from poc.storage.custom_intake import (
    LOG_RULE_VERSION, OpenSearchCustomStore, SqliteCustomStore, evaluate_preview_rule,
)

ROOT = Path(__file__).resolve().parents[2]
BASE = '/api/custom-intake/v1'
SEVERITIES = ['INFO', 'WARN', 'ERROR', 'CRITICAL', 'error', 'FATAL', 'UNKNOWN', None]


@pytest.fixture
def client():
    with TemporaryDirectory(prefix='rule-b-test-', dir=ROOT / 'poc') as folder:
        store = SqliteCustomStore(Path(folder))
        with TestClient(create_app(custom_intake=True, custom_store=store)) as session:
            yield session


def payload(rows, fmt='jsonl', source='b-logs'):
    if fmt == 'csv':
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=['timestamp', 'severity', 'message', 'source_locator'])
        writer.writeheader()
        writer.writerows(rows)
        content = buffer.getvalue()
    else:
        content = '\n'.join(json.dumps(row) for row in rows)
    return dict(filename='logs.' + fmt, format=fmt, stream='log', source_id=source,
                source_kind='SYNTHETIC', content=content)


def rows_for(severities):
    return [dict(timestamp='2026-12-29T10:00:00+07:00', severity=severity,
                 message='ERROR in text alone token=Hidden99 ops@example.com',
                 source_locator=f'event-{i}') for i, severity in enumerate(severities)]


@pytest.mark.parametrize('severity', SEVERITIES + ['Error', 'critical', 'DEBUG', ''])
def test_log_rule_matches_frozen_b_scorer(severity):
    row = dict(record_id='a' * 64, source_id='b-test', evidence_ref='ref',
               event_time=None, source_time='2026-12-29T10:00:00', quality_flags=[],
               severity=severity)
    ledger, _, _ = score({'log': [row], 'metric': []}, {}, 'test')
    rule = evaluate_preview_rule({'stream': 'log', 'severity': severity})
    assert rule['flagged'] is ledger[0]['flagged']
    assert rule['status'] == ledger[0]['status']
    assert rule['reason'] == ledger[0]['reason']
    assert rule['scoreable'] is (ledger[0]['status'] == 'scored')
    assert rule['method'] == 'rule_only'
    assert rule['rule_version'] == LOG_RULE_VERSION


@pytest.mark.parametrize('fmt', ['jsonl', 'csv'])
def test_upload_returns_b_summary_and_same_list_detail_ml_rules(client, fmt):
    # A previous upload of the same source must not inflate this upload's counts.
    assert client.post(BASE + '/uploads', json=payload(rows_for(['ERROR']))).status_code == 200
    data = payload(rows_for(SEVERITIES), fmt)
    response = client.post(BASE + '/uploads', json=data)
    assert response.status_code == 200, response.text
    body = response.json()
    summary = body['rule_summary']
    assert {k: summary[k] for k in ('input', 'scored', 'not_scoreable', 'flagged', 'unflagged')} == {
        'input': 8, 'scored': 4, 'not_scoreable': 4, 'flagged': 2, 'unflagged': 2,
    }
    assert summary['scope'] == 'upload'
    assert summary['method'] == 'rule_only'
    assert summary['rule_version'] == LOG_RULE_VERSION
    assert summary['alerts_truncated'] is False
    assert [a['severity'] for a in summary['alerts']] == ['ERROR', 'CRITICAL']
    assert all(a['preview_rule']['flagged'] is True for a in summary['alerts'])
    assert 'Hidden99' not in response.text and 'ops@example.com' not in response.text
    assert all('[REDACTED]' in a['message_redacted'] for a in summary['alerts'])
    repeat = client.post(BASE + '/uploads', json=data).json()['rule_summary']
    assert {k: repeat[k] for k in ('input', 'flagged', 'not_scoreable')} == {
        'input': 8, 'flagged': 2, 'not_scoreable': 4,
    }
    # Query only IDs from this upload, because older data is deliberately retained.
    current_hash = body['file_sha256']
    listed = client.get(BASE + '/records', params={'stream': 'log', 'source_id': 'b-logs', 'limit': 100}).json()
    items = [r for r in listed['items'] if r['source_file_sha256'] == current_hash]
    assert len(items) == 8
    flagged = client.get(BASE + '/records', params={
        'stream': 'log', 'source_id': 'b-logs', 'rule_only_flagged': True, 'limit': 100,
    }).json()
    assert all(r['severity'] in ('ERROR', 'CRITICAL') for r in flagged['items'])
    assert {r['record_id'] for r in flagged['items'] if r['source_file_sha256'] == current_hash} == {
        r['record_id'] for r in summary['alerts']
    }
    for item in items:
        detail = client.get(BASE + '/records/log/' + item['record_id']).json()['record']
        assert detail['preview_rule'] == item['preview_rule']
        if item['severity'] not in ('INFO', 'WARN', 'ERROR', 'CRITICAL'):
            assert detail['preview_rule']['flagged'] is None
            assert detail['preview_rule']['reason'] == 'unknown-severity'
    ml = client.post(BASE + '/analyze-ml', json={
        'stream': 'log', 'source_id': 'b-logs', 'filter_mode': 'all', 'limit': 100,
    })
    assert ml.status_code == 200, ml.text
    for item in ml.json()['items']:
        assert item['ml_analysis']['rule'] == evaluate_preview_rule(item)


def test_summary_excludes_quarantine_duplicates_and_skipped_rows(client):
    rows = rows_for(['ERROR', None])
    rows += [rows[0], {'timestamp': 'bad-date', 'message': 'password=NeverEcho'}]
    data = payload(rows)
    data['content'] += '\n\n'
    response = client.post(BASE + '/uploads', json=data)
    assert response.status_code == 200
    body = response.json()
    assert body['counts'] == dict(input=5, accepted=2, acked=2, duplicates=1, quarantined=1, skipped=1)
    summary = body['rule_summary']
    assert (summary['input'], summary['flagged'], summary['not_scoreable']) == (2, 1, 1)
    assert 'NeverEcho' not in response.text


def test_alert_preview_is_bounded_but_counts_cover_whole_upload(client):
    response = client.post(BASE + '/uploads', json=payload(rows_for(['ERROR'] * 55)))
    summary = response.json()['rule_summary']
    assert summary['input'] == summary['scored'] == summary['flagged'] == 55
    assert len(summary['alerts']) == 50
    assert summary['alerts_truncated'] is True
    result = client.get(BASE + '/records?stream=log&rule_only_flagged=true&limit=100').json()
    assert result['total'] == 55


def test_empty_accepted_batch_has_no_fabricated_rule_results(client):
    response = client.post(BASE + '/uploads', json=payload([{'timestamp': 'bad', 'message': 'bad'}]))
    assert response.status_code == 200
    summary = response.json()['rule_summary']
    assert summary['input'] == summary['scored'] == summary['not_scoreable'] == summary['flagged'] == 0
    assert summary['alerts'] == []


def test_partial_ack_is_not_upload_success():
    class PartialStore:
        def ingest_batch(self, stream, records):
            return {'acked': 0}
    with TestClient(create_app(custom_intake=True, custom_store=PartialStore())) as session:
        response = session.post(BASE + '/uploads', json=payload(rows_for(['ERROR'])))
    assert response.status_code == 503
    assert 'rule_summary' not in response.json()


def test_opensearch_flag_filter_uses_exact_b_severities():
    # Captures generated DSL, not a claim of live OpenSearch verification.
    store = object.__new__(OpenSearchCustomStore)
    store._ensure_index = lambda stream, create=False: True
    requests = []
    def request(method, path, body):
        requests.append(body)
        return {'timed_out': False, '_shards': {'total': 1, 'successful': 1, 'failed': 0},
                'hits': {'total': {'value': 0}, 'hits': []}}
    store._request = request
    store.query('log', rule_only_flagged=True)
    assert {'terms': {'severity': ['CRITICAL', 'ERROR']}} in requests[0]['query']['bool']['filter']


def test_metric_upload_still_uses_custom_default_threshold(client):
    data = dict(filename='metric.jsonl', format='jsonl', stream='metric', source_id='metrics',
                source_kind='SYNTHETIC', content='\n'.join(json.dumps(dict(
                    timestamp='2026-12-29T10:00:00+07:00', metric_name='cpu', unit='percent', value=v,
                )) for v in [99.9, 100.0, None]))
    response = client.post(BASE + '/uploads', json=data)
    assert response.status_code == 200, response.text
    summary = response.json()['rule_summary']
    assert summary['method'] == 'custom_preview_rule_only' and summary['rule_version'] is None
    assert (summary['input'], summary['scored'], summary['not_scoreable'], summary['flagged']) == (3, 2, 1, 1)
