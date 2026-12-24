"""Mandatory same-input E2E acceptance, intentionally exposes current pipeline gap.

Not a local explorer contract regression. Do not deselect to claim full E2E.
Uses existing public-only synthetic producer output, never labels or exporters.
"""
from pathlib import Path
import json
import pytest
from poc.ingestion.w08_fixture import load_fixture


@pytest.mark.parametrize('stream', ['log', 'metric'])
def test_w08_registered_fixture_has_detector_prediction_lineage(stream):
    normalized = load_fixture()[stream]
    safe_refs = {r['evidence_ref'] for r in normalized}
    artifact = Path(__file__).resolve().parents[1] / 'ml/public/anomalies.json'
    payload = json.loads(artifact.read_text(encoding='utf8'))
    assert payload['data_kind'] == 'SYNTHETIC'
    outputs = [r for r in payload['items'] if r['stream'] == stream and r['flagged']]
    assert outputs, 'Need actual flagged producer output, not empty coverage'
    linked = [r for r in outputs if set(r['evidence_refs']) & safe_refs]
    assert len(linked) == len(outputs), (
        f'PIPELINE GAP: {stream}: {len(linked)}/{len(outputs)} flagged outputs link '
        f'to {len(normalized)} normalized W08 fixture records; existing tutorial '
        'producer uses independent windows, not the registered 53-row fixture. '
        'No conversion of log lines to windows or point values is invented by QA.'
    )
