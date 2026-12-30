"""Tests for opt-in custom log/metric upload, normalization, explorer, and security boundaries."""
import json
from pathlib import Path
import re

from fastapi.testclient import TestClient
import pytest

from poc.backend.app import create_app
from poc.storage.custom_intake import (
    CONTRACT_VERSION,
    OpenSearchCustomStore,
    SqliteCustomStore,
    evaluate_preview_rule,
)
from poc.storage.opensearch import StorageError

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / 'poc' / 'frontend'


@pytest.fixture
def project_state_dir():
    import shutil
    import uuid
    base = ROOT / '.n310-test-custom-intake-tmp' / uuid.uuid4().hex
    base.mkdir(parents=True, exist_ok=True)
    yield base
    shutil.rmtree(base, ignore_errors=True)
    parent = base.parent
    if parent.exists() and not any(parent.iterdir()):
        parent.rmdir()


def test_custom_intake_disabled_by_default():
    with TestClient(create_app()) as client:
        for path in (
            '/intake',
            '/static/intake.js',
            '/static/intake.css',
            '/api/custom-intake/v1/capabilities',
            '/api/custom-intake/v1/records',
        ):
            assert client.get(path).status_code == 404
        assert client.post('/api/custom-intake/v1/uploads', json={}).status_code == 404


def test_upload_jsonl_log_redaction_quarantine_filter_and_delete(project_state_dir):
    store = SqliteCustomStore(project_state_dir)
    app = create_app(custom_intake=True, custom_store=store)
    lines = [
        json.dumps({
            'timestamp': '2026-12-29T09:00:00+07:00',
            'severity': 'INFO',
            'service': 'api-gw',
            'host': 'node-1',
            'message': 'Started cleanly',
        }),
        json.dumps({
            'timestamp': '2026-12-29T09:01:00+07:00',
            'severity': 'ERROR',
            'service': 'auth-svc',
            'host': 'node-1',
            'message': 'Auth failed for ops@example.com password=SuperSecret123 token=tok_abc',
        }),
        json.dumps({
            'timestamp': '2026-12-29T09:02:00',
            'severity': 'WARN',
            'service': 'api-gw',
            'message': 'Naive timestamp log',
        }),
        '{"timestamp":"not-a-date","message":"bad row secret=DontLeakThis"}',
        '{"timestamp":"2026-12-29T09:03:00+07:00","message":"dup","source_locator":"dup-1"}',
        '{"timestamp":"2026-12-29T09:04:00+07:00","message":"dup2","source_locator":"dup-1"}',
    ]
    with TestClient(app) as client:
        assert client.get('/intake').status_code == 200
        assert client.get('/static/intake.js').status_code == 200
        assert client.get('/static/intake.css').status_code == 200

        cap = client.get('/api/custom-intake/v1/capabilities')
        assert cap.status_code == 200
        assert cap.json()['storage_backend'] == 'LOCAL_SQLITE'
        assert cap.json()['sources'] == []

        up = client.post('/api/custom-intake/v1/uploads', json={
            'filename': 'app-logs.jsonl',
            'format': 'jsonl',
            'stream': 'log',
            'source_id': 'my-app-log',
            'source_kind': 'SYNTHETIC',
            'authorized_local': False,
            'content': '\n'.join(lines),
        })
        assert up.status_code == 200
        body = up.json()
        assert body['contract_version'] == CONTRACT_VERSION
        assert body['storage_backend'] == 'LOCAL_SQLITE'
        assert body['index'] == 'n310-custom-logs'
        assert body['counts'] == {
            'input': 6,
            'accepted': 4,
            'quarantined': 1,
            'skipped': 0,
            'duplicates': 1,
            'acked': 4,
        }
        assert body['quarantine_preview'] == [{'locator': 'line:4', 'reason': 'invalid-timestamp'}]
        assert 'DontLeakThis' not in up.text
        assert 'SuperSecret123' not in up.text

        # Query all logs and verify redaction & naive timestamp preservation
        res = client.get('/api/custom-intake/v1/records?stream=log&source_id=my-app-log&limit=2')
        assert res.status_code == 200
        page1 = res.json()
        assert page1['total'] == 4
        assert len(page1['items']) == 2
        assert page1['has_more'] is True
        assert page1['next_cursor']

        page2 = client.get(
            f"/api/custom-intake/v1/records?stream=log&source_id=my-app-log&limit=2&cursor={page1['next_cursor']}"
        ).json()
        assert len(page2['items']) == 2
        assert page2['has_more'] is False

        all_items = page1['items'] + page2['items']
        err_item = next(i for i in all_items if i['severity'] == 'ERROR')
        assert '[REDACTED]' in err_item['message_redacted']
        assert 'SuperSecret123' not in err_item['message_redacted']
        assert 'ops@example.com' not in err_item['message_redacted']
        assert err_item['preview_rule']['flagged'] is True

        naive_item = next(i for i in all_items if i['severity'] == 'WARN')
        assert naive_item['event_time'] is None
        assert naive_item['source_time'] == '2026-12-29T09:02:00'
        assert 'timestamp-without-timezone' in naive_item['quality_flags']

        # Filter by rule_only_flagged and keyword
        flagged = client.get('/api/custom-intake/v1/records?stream=log&rule_only_flagged=true').json()
        assert flagged['total'] == 1
        assert flagged['items'][0]['record_id'] == err_item['record_id']

        kw = client.get('/api/custom-intake/v1/records?stream=log&keyword=started').json()
        assert kw['total'] == 1

        # Detail route
        det = client.get(f"/api/custom-intake/v1/records/log/{err_item['record_id']}")
        assert det.status_code == 200
        assert det.json()['record']['record_id'] == err_item['record_id']
        assert client.get('/api/custom-intake/v1/records/log/not-a-hash').status_code == 404

        # List sources & delete
        sources = client.get('/api/custom-intake/v1/capabilities').json()['sources']
        assert len(sources) == 1 and sources[0]['source_id'] == 'my-app-log' and sources[0]['count'] == 4

        deleted = client.delete('/api/custom-intake/v1/sources/log/my-app-log')
        assert deleted.status_code == 200
        assert deleted.json()['deleted'] == 4
        assert client.get('/api/custom-intake/v1/records?stream=log').json()['total'] == 0


def test_upload_csv_metrics_and_threshold_boundary(project_state_dir):
    store = SqliteCustomStore(project_state_dir)
    app = create_app(custom_intake=True, custom_store=store)
    csv_text = '\n'.join([
        'timestamp,metric_name,service,host,value,unit',
        '2026-12-29T09:00:00+07:00,cpu_pct,web-1,h1,50.0,percent',
        '2026-12-29T09:01:00+07:00,cpu_pct,web-1,h1,100.0,percent',
        '2026-12-29T09:02:00+07:00,cpu_pct,web-1,h1,,percent',
        '2026-12-29T09:03:00+07:00,cpu_pct,web-1,h1,125.5,percent',
    ])
    with TestClient(app) as client:
        up = client.post('/api/custom-intake/v1/uploads', json={
            'filename': 'metrics.csv',
            'format': 'csv',
            'stream': 'metric',
            'source_id': 'web-metrics',
            'source_kind': 'SYNTHETIC',
            'content': csv_text,
        })
        assert up.status_code == 200
        assert up.json()['counts']['acked'] == 4

        # Strict >= rule comparator: 100.0 and 125.5 are flagged; null is not scoreable
        res = client.get('/api/custom-intake/v1/records?stream=metric&rule_only_flagged=true&metric_threshold=100')
        assert res.status_code == 200
        body = res.json()
        assert body['total'] == 2
        assert sorted(i['value'] for i in body['items']) == [100.0, 125.5]

        # Time range filter [start, end)
        sliced = client.get(
            '/api/custom-intake/v1/records?stream=metric'
            '&start=2026-12-29T09:00:00%2B07:00&end=2026-12-29T09:02:00%2B07:00'
        )
        assert sliced.status_code == 200
        assert sliced.json()['total'] == 2


def test_security_negatives_and_503_on_storage_failure(project_state_dir):
    store = SqliteCustomStore(project_state_dir)
    app = create_app(custom_intake=True, custom_store=store)
    with TestClient(app) as client:
        # Path traversal filename rejected
        r = client.post('/api/custom-intake/v1/uploads', json={
            'filename': '../evil.jsonl',
            'format': 'jsonl',
            'stream': 'log',
            'source_id': 's1',
            'source_kind': 'SYNTHETIC',
            'content': '{"timestamp":"2026-12-29T09:00:00+07:00","message":"hi"}',
        })
        assert r.status_code == 422

        # VNPT_AUTHORIZED without authorized_local rejected
        r = client.post('/api/custom-intake/v1/uploads', json={
            'filename': 'vnpt.jsonl',
            'format': 'jsonl',
            'stream': 'log',
            'source_id': 'v1',
            'source_kind': 'VNPT_AUTHORIZED',
            'authorized_local': False,
            'content': '{"timestamp":"2026-12-29T09:00:00+07:00","message":"hi"}',
        })
        assert r.status_code == 422

        # Extra unknown JSON field rejected (extra='forbid')
        r = client.post('/api/custom-intake/v1/uploads', json={
            'filename': 'a.jsonl',
            'format': 'jsonl',
            'stream': 'log',
            'source_id': 's1',
            'source_kind': 'SYNTHETIC',
            'content': '{"timestamp":"2026-12-29T09:00:00+07:00","message":"hi"}',
            'file_path': 'C:/Windows/win.ini',
        })
        assert r.status_code == 422

        # Naive time filter rejected
        r = client.get('/api/custom-intake/v1/records?stream=log&start=2026-12-29T00:00:00')
        assert r.status_code == 422

    # Failing storage returns 503 (no silent fallback)
    class BrokenStore:
        storage_backend = 'OPENSEARCH'
        def health(self): raise StorageError('down')
        def list_sources(self): raise StorageError('down')
        def ingest_batch(self, stream, docs): raise StorageError('down')
        def query(self, *a, **kw): raise StorageError('down')
        def get_record(self, *a, **kw): raise StorageError('down')
        def clear_source(self, *a, **kw): raise StorageError('down')

    broken_app = create_app(custom_intake=True, custom_store=BrokenStore())
    with TestClient(broken_app) as client:
        assert client.get('/api/custom-intake/v1/capabilities').status_code == 503
        assert client.get('/api/custom-intake/v1/records?stream=log').status_code == 503
        assert client.post('/api/custom-intake/v1/uploads', json={
            'filename': 'ok.jsonl',
            'format': 'jsonl',
            'stream': 'log',
            'source_id': 's1',
            'source_kind': 'SYNTHETIC',
            'content': '{"timestamp":"2026-12-29T09:00:00+07:00","message":"hi"}',
        }).status_code == 503


def test_opensearch_store_url_guard_and_preview_rule():
    with pytest.raises(ValueError):
        OpenSearchCustomStore('http://127.0.0.1:9200', Path('ca.pem'), Path('sec'))
    with pytest.raises(ValueError):
        OpenSearchCustomStore('https://10.0.0.5:9200', Path('ca.pem'), Path('sec'))
    assert evaluate_preview_rule({'stream': 'metric', 'value': 100.0}, metric_threshold=100.0)['flagged'] is True
    assert evaluate_preview_rule({'stream': 'metric', 'value': 99.9}, metric_threshold=100.0)['flagged'] is False
    assert evaluate_preview_rule({'stream': 'metric', 'value': None}, metric_threshold=100.0)['scoreable'] is False


def test_cli_ingest_custom_sqlite_roundtrip(project_state_dir):
    from poc.tools.ingest_custom import main as cli_main
    sample = project_state_dir / 'cli_input.jsonl'
    sample.write_text(
        json.dumps({
            'timestamp': '2026-12-29T12:00:00+07:00',
            'severity': 'ERROR',
            'service': 'payments',
            'message': 'Timeout user=ops@example.com secret=Hidden99',
        }) + '\n',
        encoding='utf-8',
    )
    state_dir = project_state_dir / 'db'
    assert cli_main([
        '--storage', 'sqlite',
        '--state-root', str(state_dir),
        '--input', str(sample),
        '--stream', 'log',
        '--source-id', 'cli-payments',
        '--source-kind', 'SYNTHETIC',
    ]) == 0
    store = SqliteCustomStore(state_dir)
    res = store.query('log', source_id='cli-payments')
    assert res['total'] == 1
    assert 'Hidden99' not in res['items'][0]['message_redacted']
    assert '[REDACTED]' in res['items'][0]['message_redacted']
    assert cli_main(['--storage', 'sqlite', '--state-root', str(state_dir), '--delete-source', 'log:cli-payments']) == 0
    assert store.query('log', source_id='cli-payments')['total'] == 0


def test_ml_isolation_forest_and_canonical_export(project_state_dir):
    store = SqliteCustomStore(project_state_dir)
    app = create_app(custom_intake=True, custom_store=store)
    metric_rows = [
        f'2026-12-29T09:{i:02d}:00+07:00,req_rate,gw,h1,{20.0 + (i % 5)},rps'
        for i in range(25)
    ]
    # Add one missing gap and one clear outlier (450.0)
    metric_rows.append('2026-12-29T09:30:00+07:00,req_rate,gw,h1,,rps')
    metric_rows.append('2026-12-29T09:31:00+07:00,req_rate,gw,h1,450.0,rps')
    csv_text = 'timestamp,metric_name,service,host,value,unit\n' + '\n'.join(metric_rows)

    log_lines = [
        json.dumps({
            'timestamp': f'2026-12-29T10:{i:02d}:00+07:00',
            'severity': 'INFO',
            'service': 'worker',
            'message': f'Normal heartbeat tick {i}',
        })
        for i in range(24)
    ]
    # Rare anomalous WARN (missed by ERROR-only rule, caught by Isolation Forest!) + 1 ERROR
    log_lines.append(json.dumps({
        'timestamp': '2026-12-29T10:40:00+07:00',
        'severity': 'WARN',
        'service': 'quorum-election',
        'message': 'Unexpected socket shutdown and broken channel timeout during quorum sync!!!',
    }))
    log_lines.append(json.dumps({
        'timestamp': '2026-12-29T10:41:00+07:00',
        'severity': 'ERROR',
        'service': 'quorum-election',
        'message': 'Fatal exception on leader socket close',
    }))

    with TestClient(app) as client:
        assert client.post('/api/custom-intake/v1/uploads', json={
            'filename': 'm.csv', 'format': 'csv', 'stream': 'metric',
            'source_id': 'ml-metrics', 'source_kind': 'SYNTHETIC', 'content': csv_text,
        }).status_code == 200
        assert client.post('/api/custom-intake/v1/uploads', json={
            'filename': 'l.jsonl', 'format': 'jsonl', 'stream': 'log',
            'source_id': 'ml-logs', 'source_kind': 'SYNTHETIC', 'content': '\n'.join(log_lines),
        }).status_code == 200

        # Metric ML analysis: outlier 450.0 must be top IF score & flagged; null gap not_scoreable=1
        m_res = client.post('/api/custom-intake/v1/analyze-ml', json={
            'stream': 'metric', 'source_id': 'ml-metrics', 'quantile': 0.95,
            'metric_threshold': 100.0, 'filter_mode': 'all',
        })
        assert m_res.status_code == 200, m_res.text
        mb = m_res.json()
        assert mb['canonical_complete'] is False
        assert mb['counts']['input'] == 27
        assert mb['counts']['scoreable'] == 26
        assert mb['counts']['not_scoreable'] == 1
        assert mb['counts']['iforest_flagged'] >= 1
        top_m = mb['items'][0]
        assert top_m['value'] == 450.0
        assert top_m['ml_analysis']['iforest']['comparator'] == '>'
        assert top_m['ml_analysis']['iforest']['flagged'] is True
        assert top_m['ml_analysis']['rule']['comparator'] == '>='
        assert top_m['ml_analysis']['rule']['flagged'] is True
        gap_m = next(x for x in mb['items'] if x['value'] is None)
        assert gap_m['ml_analysis']['scoreable'] is False
        assert gap_m['ml_analysis']['iforest'] is None

        # Log ML analysis: rare anomalous log messages get top IF scores; deterministic across runs
        l_res1 = client.post('/api/custom-intake/v1/analyze-ml', json={
            'stream': 'log', 'source_id': 'ml-logs', 'quantile': 0.92, 'filter_mode': 'hybrid',
        })
        l_res2 = client.post('/api/custom-intake/v1/analyze-ml', json={
            'stream': 'log', 'source_id': 'ml-logs', 'quantile': 0.92, 'filter_mode': 'hybrid',
        })
        assert l_res1.status_code == 200 and l_res1.json() == l_res2.json()
        flagged_msgs = [x['message_redacted'] for x in l_res1.json()['items']]
        assert any('Unexpected socket shutdown' in msg for msg in flagged_msgs)
        assert any('Fatal exception' in msg for msg in flagged_msgs)

        # Validation negative: invalid quantile & unknown source
        assert client.post('/api/custom-intake/v1/analyze-ml', json={
            'stream': 'log', 'source_id': 'ml-logs', 'quantile': 0.1,
        }).status_code == 422
        assert client.post('/api/custom-intake/v1/analyze-ml', json={
            'stream': 'log', 'source_id': 'does-not-exist', 'quantile': 0.95,
        }).status_code == 404

        # Canonical JSONL export endpoint
        exp = client.get('/api/custom-intake/v1/export/metric/ml-metrics')
        assert exp.status_code == 200
        assert exp.json()['count'] == 27 and len(exp.json()['items']) == 27
        assert client.get('/api/custom-intake/v1/export/metric/missing-src').status_code == 404


def test_intake_frontend_static_guardrails():
    intake_html = (FRONTEND / 'intake.html').read_text(encoding='utf-8')
    index_html = (FRONTEND / 'index.html').read_text(encoding='utf-8')
    intake_js = (FRONTEND / 'intake.js').read_text(encoding='utf-8')
    custom_explore_js = (FRONTEND / 'custom-explore.js').read_text(encoding='utf-8')
    shell_js = (FRONTEND / 'shell.js').read_text(encoding='utf-8')
    css = (FRONTEND / 'intake.css').read_text(encoding='utf-8')
    shell_css = (FRONTEND / 'shell.css').read_text(encoding='utf-8')
    upgrade_js = (FRONTEND / 'upgrade-status.js').read_text(encoding='utf-8')

    assert 'src="/static/intake.js"' in intake_html
    assert 'href="/static/intake.css"' in intake_html
    assert 'href="/static/shell.css"' in intake_html
    assert 'src="/static/shell.js"' in intake_html
    for token in ('id="http-status-badge"', 'id="upload-dialog"', 'id="delete-dialog"', 'id="sources-list"'):
        assert token in intake_html
    # Custom Explorer and ML moved cleanly from /intake to /
    assert 'id="ml-form"' not in intake_html
    for token in ('id="custom-explorer-reset"', 'id="http-status-badge"', 'id="ml-form"', 'id="ml-results"'):
        assert token in index_html
    assert not re.search(r'https?://|<script[^>]*>\s*[^<]', intake_html)
    for script_code in (intake_js, custom_explore_js, shell_js, upgrade_js):
        assert 'innerHTML' not in script_code
        assert 'eval(' not in script_code
        assert 'textContent' in script_code
    assert 'clearFilters' in custom_explore_js
    assert 'evidence-inspector' in upgrade_js
    assert '@media (max-width: 900px)' in css
    assert ':focus-visible' in shell_css
    assert 'prefers-reduced-motion' in css
