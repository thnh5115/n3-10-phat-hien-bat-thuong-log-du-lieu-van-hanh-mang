import json
from pathlib import Path

import pytest

from poc.ingestion.pipeline import ingest_file, main


def test_jsonl_locator_identity_counts_and_redaction(tmp_path):
    source = tmp_path / 'source.jsonl'
    rows = [
        {'timestamp': '2026-01-01T00:00:00+07:00', 'message': 'user=alice password=secret', 'host': 'h1'},
        {'timestamp': '2026-01-01T00:00:00+07:00', 'message': 'user=alice password=secret', 'host': 'h1'},
        {'timestamp': 'invalid', 'message': 'bad'},
        {'timestamp': '2026-01-01T00:00:00+07:00', 'message': 'x', 'label': 'private'},
    ]
    source.write_text('\n'.join(json.dumps(r) for r in rows), encoding='utf8')
    result = ingest_file(source, stream='log', source_id='local', source_kind='SYNTHETIC')
    assert result.counts == {'input': 4, 'accepted': 2, 'quarantined': 2, 'skipped': 0, 'duplicates': 0}
    assert result.records[0]['record_id'] != result.records[1]['record_id']
    assert 'secret' not in str(result.records)
    assert result.records[0]['message_redacted'] == 'user=[REDACTED] password=[REDACTED]'
    assert all(set(error) == {'locator', 'reason'} for error in result.quarantine)
    assert ingest_file(source, stream='log', source_id='local', source_kind='SYNTHETIC').records == result.records


def test_metric_csv_and_missing_unit_or_nonfinite_are_quarantined(tmp_path):
    source = tmp_path / 'metrics.csv'
    source.write_text('timestamp,metric_name,value,unit\n2026-01-01T00:00:00Z,cpu,1.5,percent\n2026-01-01T00:00:00Z,cpu,NaN,percent\n2026-01-01T00:00:00Z,cpu,2,\n', encoding='utf8')
    result = ingest_file(source, stream='metric', source_id='m', source_kind='PUBLIC_SYNTHETIC')
    assert result.counts == {'input': 3, 'accepted': 1, 'quarantined': 2, 'skipped': 0, 'duplicates': 0}
    assert result.records[0]['value'] == 1.5
    assert result.records[0]['unit'] == 'percent'
    assert result.records[0]['timezone_status'] == 'explicit'


def test_vnpt_file_only_requires_authorization_and_keeps_unknown_timezone(tmp_path):
    source = tmp_path / 'local.jsonl'
    source.write_text(json.dumps({'timestamp': '2026-01-01T01:00:00', 'message': 'ok'}), encoding='utf8')
    with pytest.raises(ValueError):
        ingest_file(source, stream='log', source_id='v', source_kind='VNPT_AUTHORIZED')
    result = ingest_file(source, stream='log', source_id='v', source_kind='VNPT_AUTHORIZED', authorized_local=True)
    assert result.records[0]['timezone_status'] == 'unknown'
    assert result.records[0]['event_time'] is None
    assert 'timestamp-without-timezone' in result.records[0]['quality_flags']


def test_caps_and_cli_output_separation(tmp_path):
    source = tmp_path / 'a.jsonl'
    source.write_text(json.dumps({'timestamp': '2026-01-01T00:00:00Z', 'message': 'ok'}), encoding='utf8')
    with pytest.raises(ValueError):
        ingest_file(source, stream='log', source_id='x', source_kind='SYNTHETIC', max_bytes=1)
    with pytest.raises(ValueError):
        ingest_file(source, stream='log', source_id='x', source_kind='SYNTHETIC', max_rows=0)
    output = tmp_path / 'normalized.jsonl'
    quarantine = tmp_path / 'quarantine.jsonl'
    assert main(['--input', str(source), '--output', str(output), '--quarantine', str(quarantine), '--stream', 'log', '--source-id', 'x', '--source-kind', 'SYNTHETIC']) == 0
    assert len(output.read_text().splitlines()) == 1
    assert quarantine.read_text() == ''
    with pytest.raises(SystemExit):
        main(['--input', str(source), '--output', str(Path(__file__).resolve().parents[1] / 'ml' / 'public' / 'bad.jsonl'),
              '--quarantine', str(quarantine), '--stream', 'log', '--source-id', 'x', '--source-kind', 'SYNTHETIC'])
    with pytest.raises(ValueError):
        ingest_file(Path('https://example.org/data.jsonl'), stream='log', source_id='x', source_kind='SYNTHETIC')
