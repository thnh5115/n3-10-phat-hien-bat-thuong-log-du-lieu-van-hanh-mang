"""W08 frontend contract guardrails; browser acceptance is separate."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "frontend"


def test_explorer_shell_has_real_forms_paging_and_accessible_metric_output():
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    for token in ('id="view-logs"', 'id="view-metrics"', 'id="view-anomalies"',
                  'id="explorer-form"', 'id="source_id"', 'id="start"', 'id="end"',
                  'id="keyword"', 'id="severity"', 'id="metric_name"', 'id="entity"',
                  'id="page-next"', 'id="page-back"', 'id="metric-table"',
                  'id="metric-chart"', 'id="explorer-detail"', 'aria-live="polite"'):
        assert token in html
    # Calendar input is explicitly UTC; serialization is covered by JS units.
    assert 'id="start" name="start" type="datetime-local"' in html
    assert 'id="end" name="end" type="datetime-local"' in html
    assert 'Từ ngày giờ (UTC)' in html
    assert 'src="/static/filter-controls.js"' in html
    assert 'N310Filters?.utcValue' in (ROOT / 'app.js').read_text(encoding='utf-8')


def test_explorer_api_contract_and_safe_navigation():
    code = (ROOT / "app.js").read_text(encoding="utf-8")
    for token in ('/api/w08/logs', '/api/w08/${explorer.view}', '/api/w08/evidence/',
                  "['logs', 'metrics', 'anomalies', 'legacy']", 'URLSearchParams', 'encodeURIComponent',
                  'AbortController', 'next_cursor', 'has_more', 'total',
                  'contract_version', 'n310-w08-local-v1', 'textContent',
                  'source_time', 'quality_flags', 'PUBLIC_REAL', 'SYNTHETIC'):
        assert token in code
    assert 'innerHTML' not in code
    assert 'eval(' not in code
    assert 'Math.random' not in code
