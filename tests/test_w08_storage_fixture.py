import json
from pathlib import Path
from poc.ingestion.pipeline import ingest_file
from poc.ingestion.w08_fixture import load_fixture


def test_synthetic_null_gap_normalizes_without_zero_filling(tmp_path):
    path = tmp_path / 'gap.jsonl'
    path.write_text(json.dumps({'timestamp': '2026-12-20T00:00:00+00:00', 'metric_name': 'rate', 'unit': 'requests_per_second', 'value': None}) + '\n', encoding='utf8')
    result = ingest_file(path, stream='metric', source_id='w08-metric', source_kind='SYNTHETIC')
    assert result.counts['accepted'] == 1
    assert result.records[0]['value'] is None
    assert 'missing-value' in result.records[0]['quality_flags']


def test_fixture_repeat_is_identity_stable():
    left, right = load_fixture(), load_fixture()
    assert left == right
    assert all(len({r['record_id'] for r in left[s]}) == len(left[s]) for s in ('log','metric'))
    assert not any('label' in json.dumps(left[s]).lower() for s in ('log','metric'))
