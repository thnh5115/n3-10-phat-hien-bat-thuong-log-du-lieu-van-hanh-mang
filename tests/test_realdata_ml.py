import hashlib
import json
from pathlib import Path

import pytest

from poc.ml.realdata import load_records, split_records, train_and_freeze, verify_freeze
from poc.ml.realdata.private_evaluator import evaluate_private
from poc.ml.realdata.development_eval import evaluate_bgl_validation

ROOT = Path(__file__).resolve().parents[1]


def test_real_sources_provenance_and_no_labels_in_envelopes():
    for source in ('bgl_2k', 'nab_speed_7578'):
        records = load_records(source, ROOT)
        assert records and len({r['record_id'] for r in records}) == len(records)
        assert all(set(r) == {'source_id', 'source_kind', 'record_id', 'timestamp', 'host', 'service', 'severity', 'message', 'metric_name', 'value', 'provenance'} for r in records)
        assert all(set(r['provenance']) == {'file_sha256', 'locator'} for r in records)
        assert all('label' not in json.dumps(r).lower() for r in records)


def test_split_chronological_group_disjoint_and_hash_guard():
    records = load_records('bgl_2k', ROOT)
    split = split_records(records)
    assert set(split) == {'train', 'validation', 'holdout'}
    assert all(split[k] for k in split)
    assert not (set(split['train']) & set(split['validation']) | set(split['holdout']) & set(split['train']) | set(split['validation']) & set(split['holdout']))
    by_id = {r['record_id']: r for r in records}
    assert max(by_id[i]['timestamp'] for i in split['train']) < min(by_id[i]['timestamp'] for i in split['validation'])
    assert max(by_id[i]['timestamp'] for i in split['validation']) < min(by_id[i]['timestamp'] for i in split['holdout'])
    with pytest.raises(ValueError, match='sha256'):
        load_records('bgl_2k', ROOT, expected_sha256='0' * 64)


def test_freeze_predictions_are_label_free_and_tampering_rejected(tmp_path):
    output = train_and_freeze(ROOT, tmp_path)
    assert set(output) == {'bgl_2k', 'nab_speed_7578'}
    for source in output:
        folder = tmp_path / source
        manifest = json.loads((folder / 'freeze.json').read_text())
        assert manifest['canonical_complete'] is False
        assert manifest['evaluation_status'] == 'QA_ONLY_FINAL_HOLDOUT_NOT_SCORED'
        preds = json.loads((folder / 'holdout_predictions.json').read_text())
        assert preds and all('label' not in json.dumps(row).lower() for row in preds)
        assert verify_freeze(folder)['source_id'] == source
        preds[0]['unit_id'] = preds[1]['unit_id']
        (folder / 'holdout_predictions.json').write_text(json.dumps(preds))
        with pytest.raises(ValueError):
            verify_freeze(folder)


def test_private_evaluator_rejects_untrusted_location_and_bad_coverage(tmp_path):
    output = tmp_path / 'runs'
    train_and_freeze(ROOT, output)
    folder = output / 'bgl_2k'
    labels = tmp_path / 'custodian' / 'labels.json'
    labels.parent.mkdir()
    ids = json.loads((folder / 'freeze.json').read_text())['split_ids']['holdout']
    labels.write_text(json.dumps({'label_granularity': 'message_alert', 'labels': {i: 0 for i in ids}}))
    with pytest.raises(ValueError, match='custodian'):
        evaluate_private(folder, labels, tmp_path / 'release.json', custodian_root=tmp_path / 'other')
    with pytest.raises(ValueError, match='outside public serving'):
        evaluate_private(folder, ROOT / 'datasets/bgl/BGL_2k.log', tmp_path / 'release.json', custodian_root=ROOT)
    labels.write_text(json.dumps({'label_granularity': 'message_alert', 'labels': {ids[0]: 1}}))
    # Test-fixture handoff identities: real QA must obtain these independently.
    anchors = {'trusted_freeze_sha256': hashlib.sha256((folder / 'freeze.json').read_bytes()).hexdigest(),
               'trusted_predictions_sha256': hashlib.sha256((folder / 'holdout_predictions.json').read_bytes()).hexdigest()}
    # Point at an allowlisted release destination so this negative test reaches the
    # coverage check; the fixture is deliberately incomplete and must never release.
    release = ROOT.parent / '.phase2-evaluation-private' / ('rejected-' + tmp_path.name + '.json')
    assert not release.exists()
    with pytest.raises(ValueError, match='coverage'):
        evaluate_private(folder, labels, release, custodian_root=labels.parent, **anchors)
    assert not release.exists()


def test_bgl_development_evaluation_only_validation_not_holdout(tmp_path):
    train_and_freeze(ROOT, tmp_path / 'runs')
    result = evaluate_bgl_validation(ROOT, tmp_path / 'runs' / 'bgl_2k')
    assert result['evaluation_kind'] == 'PUBLIC_BGL_VALIDATION_ONLY'
    assert result['support'] == json.loads((tmp_path / 'runs/bgl_2k/integrity.json').read_text())['validation_rows']
    assert all(set(result['results'][k]) >= {'precision', 'recall', 'f1', 'average_precision', 'fpr'} for k in ('baseline', 'iforest'))
