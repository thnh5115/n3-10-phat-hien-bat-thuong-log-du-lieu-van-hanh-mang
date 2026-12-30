"""Direct raw-log upload, using synthetic BGL/Zookeeper-shaped records."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from fastapi.testclient import TestClient

from poc.backend.app import create_app
from poc.backend.custom_intake import normalize_custom_text
from poc.storage.custom_intake import SqliteCustomStore


BASE = '/api/custom-intake/v1'
BGL = ('BENCHMARK_ALERT_DO_NOT_STAGE 1767225600 2026.01.01 node-1 '
       '2026-01-01-00.00.00.000000 node-1 RAS KERNEL ERROR '
       'Connection refused token=RawSecret ops@example.com')
ZK = ('2026-01-01 00:00:00,123 - WARN '
      '[SendWorker:123:QuorumCnxManager$SendWorker@688] - '
      'Request timed out password=RawSecret ops@example.com')


def normalize(content, **kwargs):
    return normalize_custom_text(content, fmt='log', stream='log',
        source_id='raw-test', source_kind='SYNTHETIC', **kwargs)


@pytest.mark.parametrize('content,kind,severity,time,service', [
    (BGL, 'bgl', 'ERROR', '2026-01-01T00:00:00+00:00', 'KERNEL'),
    (ZK, 'zookeeper', 'WARN', None, 'QuorumCnxManager.SendWorker'),
])
def test_detect_normalize_redact_and_keep_original_file_identity(content, kind, severity, time, service):
    result = normalize('\ufeff' + content + '\r\n')
    assert result['detected_log_format'] == kind
    assert result['file_sha256'] == hashlib.sha256(('\ufeff' + content + '\r\n').encode()).hexdigest()
    assert result['counts'] == dict(input=1, accepted=1, quarantined=0, skipped=0, duplicates=0)
    row = result['records'][0]
    assert row['source_locator'] == 'line:1'
    assert row['severity'] == severity and row['service'] == service
    assert row['event_time'] == time
    assert row['timezone_status'] == ('explicit' if time else 'unknown')
    assert row['host'] == ('node-1' if time else None)
    if time is None:
        assert row['source_time'] == '2026-01-01T00:00:00.123'
        assert 'timestamp-without-timezone' in row['quality_flags']
    serialized = json.dumps(result)
    for forbidden in ('BENCHMARK_ALERT_DO_NOT_STAGE', 'RawSecret', 'ops@example.com'):
        assert forbidden not in serialized
    assert '[REDACTED]' in row['message_redacted']


def test_partial_invalid_and_blank_lines_reconcile_without_raw_quarantine():
    bad_time = ZK.replace('2026-01-01', '2026-99-99')
    result = normalize('bad token=DoNotEcho\n\n' + ZK + '\n' + bad_time)
    assert result['counts'] == dict(input=4, accepted=1, quarantined=2, skipped=1, duplicates=0)
    assert result['records'][0]['source_locator'] == 'line:3'
    assert result['quarantine'] == [
        {'locator': 'line:1', 'reason': 'invalid-raw-log-line'},
        {'locator': 'line:4', 'reason': 'invalid-timestamp'},
    ]
    assert 'DoNotEcho' not in json.dumps(result)


@pytest.mark.parametrize('content', ['unsupported raw log', '   \n', BGL + '\n' + ZK])
def test_unsupported_empty_or_mixed_formats_fail(content):
    with pytest.raises(ValueError):
        normalize(content)


def test_raw_log_limits_and_extreme_epoch_are_bounded():
    with pytest.raises(ValueError, match='row limit'):
        normalize(ZK + '\n' + ZK, max_rows=1)
    with pytest.raises(ValueError, match='bytes'):
        normalize(ZK, max_bytes=10)
    result = normalize(BGL.replace('1767225600', '999999999999'))
    assert result['counts']['quarantined'] == 1
    assert result['quarantine'][0]['reason'] == 'invalid-timestamp'


@pytest.fixture
def client():
    root = Path(__file__).resolve().parents[2]
    with TemporaryDirectory(prefix='raw-log-test-', dir=root) as folder:
        with TestClient(create_app(custom_intake=True, custom_store=SqliteCustomStore(Path(folder)))) as session:
            yield session


def payload(content=BGL, **changes):
    return dict(filename='sample.LOG', format='log', stream='log', source_id='raw-test',
                source_kind='SYNTHETIC', content=content) | changes


@pytest.mark.parametrize('line,kind', [(BGL, 'bgl'), (ZK, 'zookeeper')])
def test_upload_explorer_export_and_existing_ml_work_without_conversion(client, line, kind):
    content = '\n'.join(line.replace('00:00:00,123', f'00:00:0{i},123')
                        .replace('Connection refused', f'Connection refused {i}') for i in range(5))
    capabilities = client.get(BASE + '/capabilities').json()
    assert 'log' in capabilities['supported_formats']
    assert capabilities['raw_log_formats'] == ['bgl', 'zookeeper']
    first = client.post(BASE + '/uploads', json=payload(content))
    assert first.status_code == 200, first.text
    body = first.json()
    assert body['detected_log_format'] == kind and body['input_format'] == 'log'
    assert body['counts']['accepted'] == body['counts']['acked'] == 5
    assert body['rule_summary']['input'] == body['rule_v2_summary']['input'] == 5
    retry = client.post(BASE + '/uploads', json=payload(content))
    assert retry.status_code == 200
    exported = client.get(BASE + '/export/log/raw-test')
    assert exported.status_code == 200 and exported.json()['count'] == 5
    page = client.get(BASE + '/records?stream=log&source_id=raw-test').json()
    assert page['total'] == 5
    analyzed = client.post(BASE + '/analyze-ml', json=dict(stream='log', source_id='raw-test', filter_mode='all'))
    assert analyzed.status_code == 200, analyzed.text
    assert len(analyzed.json()['items']) == 5
    for response in (first, exported, analyzed):
        for forbidden in ('BENCHMARK_ALERT_DO_NOT_STAGE', 'RawSecret', 'ops@example.com'):
            assert forbidden not in response.text


@pytest.mark.parametrize('changes', [
    {'stream': 'metric'}, {'format': 'jsonl'}, {'filename': '../sample.log'},
    {'filename': 'sample.txt'}, {'source_kind': 'VNPT_AUTHORIZED'},
    {'content': 'unknown format'}, {'content': BGL + '\n' + ZK},
])
def test_rejected_raw_upload_does_not_write_to_storage(client, changes):
    response = client.post(BASE + '/uploads', json=payload(**changes))
    assert response.status_code == 422
    assert client.get(BASE + '/capabilities').json()['sources'] == []


def test_invalid_line_is_reported_without_echoing_input(client):
    response = client.post(BASE + '/uploads', json=payload(BGL + '\nBad password=NeverEcho'))
    assert response.status_code == 200
    assert response.json()['counts']['quarantined'] == 1
    assert 'NeverEcho' not in response.text
