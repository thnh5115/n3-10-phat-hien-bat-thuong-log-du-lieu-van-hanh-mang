"""Static contract checks for the opt-in point-rule view; browser/API QA is separate."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "frontend"


def test_separate_opt_in_view_preserves_legacy_explorers():
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    assert 'id="view-point-rule"' in html
    assert 'id="point-rule-workspace"' in html
    assert 'src="/static/point-rule.js"' in html
    for legacy in ('view-logs', 'view-metrics', 'view-anomalies', 'view-legacy',
                   'explorer-form', 'anomaly-workspace'):
        assert f'id="{legacy}"' in html


def test_point_rule_uses_versioned_contract_and_isolation():
    code = (ROOT / "point-rule.js").read_text(encoding="utf-8")
    for marker in ("const base = '/api/w08/point-rule-v1'", '`${base}/anomalies?', '`${base}/evidence/',
                   'n310-w08-point-rule-v1', 'coverage_verified', 'SYNTHETIC',
                   'run_id', 'recipe_id', 'next_cursor', 'has_more', 'dataset',
                   'encodeURIComponent', 'AbortController', 'textContent', 'HTTP 403'):
        assert marker in code
    for forbidden in ('innerHTML', 'Math.random', '/anomalies?stream=',
                      'iforest', 'observed', 'probability', 'model_version'):
        assert forbidden not in code


def test_point_rule_has_explicit_states_and_accessible_controls():
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    for marker in ('id="point-rule-dataset"', 'id="point-rule-stream"',
                   'id="point-rule-source"', 'id="point-rule-start"',
                   'id="point-rule-end"', 'id="point-rule-status"',
                   'id="point-rule-detail-status"', 'id="point-rule-next"',
                   'id="point-rule-back"', 'aria-live="polite"'):
        assert marker in html
    code = (ROOT / "point-rule.js").read_text(encoding="utf-8")
    for phrase in ('không có cờ trong run đã xác minh', 'không suy ra hệ thống bình thường',
                   'nhánh kiểm tra synthetic', 'không phải nhãn sự thật',
                   'Không thể xác nhận coverage'):
        assert phrase in code
