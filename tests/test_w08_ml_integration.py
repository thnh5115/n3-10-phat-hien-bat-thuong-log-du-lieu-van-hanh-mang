"""Fail-closed same-input compatibility checks; never claim detector predictions."""
import hashlib
import json
from pathlib import Path

import pytest

from poc.ingestion.w08_fixture import load_fixture
from poc.ml.w08_integration import inspect_compatibility, require_compatible

ROOT = Path(__file__).resolve().parents[1]


def test_registered_input_is_identified_without_export_or_predictions():
    fixture = load_fixture()
    result = inspect_compatibility()
    assert result['status'] == 'BLOCKED_INCOMPATIBLE_RECIPE'
    assert result['data_kind'] == 'SYNTHETIC'
    assert result['source_files'] == {
        stream: {'path': f'poc/fixtures/w08/{name}',
                 'sha256': fixture['manifest'][stream]['input_sha256']}
        for stream, name in [('log', 'logs.jsonl'), ('metric', 'metrics.jsonl')]
    }
    assert result['normalized_record_sha256'] == hashlib.sha256(json.dumps(
        {s: fixture[s] for s in ('log', 'metric')}, sort_keys=True,
        separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')).hexdigest()
    assert result['normalized_count'] == {'log': len(fixture['log']), 'metric': len(fixture['metric'])}
    assert result['recipe']['serving_sha256'] == hashlib.sha256((ROOT / 'ml/serving.py').read_bytes()).hexdigest()
    assert result['recipe']['pipeline_sha256'] == hashlib.sha256((ROOT / 'ml/pipeline.py').read_bytes()).hexdigest()
    assert 'items' not in result and 'predictions' not in result


def test_rejects_incompatible_units_and_missing_model_without_writing(tmp_path):
    before = set(tmp_path.iterdir())
    result = inspect_compatibility()
    assert result['incompatibilities']['log']['feature'] == 'log window count plus count/10 vs redacted message record'
    assert result['incompatibilities']['metric']['unit'] == 'tutorial window mean/std and >=70 vs request_rate points in requests_per_second'
    assert result['incompatibilities']['metric']['missing'] == 'one null measurement cannot be scored as finite input'
    assert result['incompatibilities']['shared']['state'] == 'tutorial model fits independent generated 78 windows per stream; no fixture-trained frozen model'
    with pytest.raises(ValueError, match='BLOCKED_INCOMPATIBLE_RECIPE'):
        require_compatible()
    assert set(tmp_path.iterdir()) == before


def test_refuses_substituted_input_instead_of_reporting_stale_lineage():
    fixture = load_fixture()
    fixture['metric'][0]['value'] = 9999.0
    with pytest.raises(ValueError, match='normalized fixture mismatch'):
        inspect_compatibility(fixture)
