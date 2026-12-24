"""Versioned point-rule producer checks; old W08 E2E remains untouched."""
import copy
import json
from pathlib import Path

import pytest

from poc.ingestion.w08_fixture import load_fixture

ROOT = Path(__file__).resolve().parents[2]


def test_registered_ledger_and_zero_flag_projection():
    from poc.ml.w08_point_rule import produce
    result = produce()
    ledger, public, manifest = (json.loads((result / name).read_text()) for name in
                                ('status_ledger.json', 'public_projection.json', 'manifest.json'))
    rows = load_fixture()
    assert len(ledger['rows']) == 53
    assert len({r['record_id'] for r in ledger['rows']}) == 53
    assert [(r['stream'], r['record_id'], r['evidence_ref']) for r in ledger['rows']] == [
        (s, r['record_id'], r['evidence_ref']) for s in ('log', 'metric') for r in rows[s]]
    assert manifest['counts']['total'] == {'input': 53, 'scored': 52, 'not_scoreable': 1, 'flagged': 0}
    assert public['items'] == []
    missing = [r for r in ledger['rows'] if r['status'] == 'not_scoreable']
    assert len(missing) == 1 and missing[0]['reason'] == 'missing-value'
    assert missing[0]['flagged'] is None and missing[0]['rule_component'] is None
    naive = next(r for r in ledger['rows'] if r['source_time'] is not None)
    assert naive['event_time'] is None and naive['timezone_status'] == 'unknown' and naive['status'] == 'scored'
    assert produce() == result


def test_invalid_normalized_input_fails_without_writing():
    from poc.ml.w08_point_rule import validate_rows, CONFIG
    rows = load_fixture()
    rows['metric'][0]['value'] = True
    with pytest.raises(ValueError):
        validate_rows(rows, CONFIG, expected_digest=None)


def test_control_branches_and_source_separation():
    from poc.ml.w08_point_rule import produce
    path = produce(control=True)
    ledger = json.loads((path / 'status_ledger.json').read_text())['rows']
    assert [(r['status'], r['flagged']) for r in ledger if r['stream'] == 'log'] == [
        ('scored', False), ('scored', False), ('scored', True), ('scored', True),
        ('not_scoreable', None), ('not_scoreable', None)]
    assert [(r['status'], r['flagged']) for r in ledger if r['stream'] == 'metric'] == [
        ('scored', False), ('scored', True), ('scored', True), ('not_scoreable', None), ('scored', True)]
    assert all(r['source_id'].startswith('w08-control-') for r in ledger)
    assert ledger[-1]['source_time'] == '2026-12-20T01:00:00' and ledger[-1]['event_time'] is None
    public = json.loads((path / 'public_projection.json').read_text())
    assert len(public['items']) == 5
    assert all('observed' not in r['rule_component'] for r in public['items'])


def test_config_and_strict_json_contract():
    from poc.ml.w08_point_rule import load_config, CONFIG, SCHEMA, strict_json
    assert load_config()['contract_version'] == 'n310-w08-point-rule-v1'
    assert SCHEMA.is_file() and CONFIG.is_file()
    with pytest.raises(ValueError, match='duplicate'):
        strict_json('{"a":1,"a":2}')
    with pytest.raises(ValueError, match='nonfinite'):
        strict_json('{"a":NaN}')


def test_producer_rejects_mutation_before_touching_published_run(monkeypatch):
    from poc.ml import w08_point_rule as rule
    path = rule.produce()
    before = {p.name: p.read_bytes() for p in path.iterdir()}
    rows = load_fixture()
    rows['metric'][0]['unit'] = 'wrong_unit'
    monkeypatch.setattr(rule, 'load_fixture', lambda: rows)
    with pytest.raises(ValueError):
        rule.produce()
    assert {p.name: p.read_bytes() for p in path.iterdir()} == before


def test_reject_wrong_units_duplicates_and_unpinned_mutations():
    from poc.ml.w08_point_rule import validate_rows, CONFIG
    for mutation in ('unit', 'duplicate', 'hash', 'nonfinite', 'bool'):
        rows = copy.deepcopy(load_fixture())
        if mutation == 'unit': rows['metric'][0]['unit'] = 'bytes'
        if mutation == 'duplicate': rows['metric'][1]['record_id'] = rows['metric'][0]['record_id']
        if mutation == 'hash': rows['log'][0]['severity'] = 'ERROR'
        if mutation == 'nonfinite': rows['metric'][0]['value'] = float('nan')
        if mutation == 'bool': rows['metric'][0]['value'] = False
        with pytest.raises(ValueError):
            validate_rows(rows, CONFIG)
