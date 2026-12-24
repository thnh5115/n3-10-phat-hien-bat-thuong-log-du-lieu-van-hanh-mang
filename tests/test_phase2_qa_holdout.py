"""Independent adversarial gates; failing cases are preserved, not xfailed.
All mutations apply to isolated copies; no real holdout labels are read.
"""
import hashlib
import json
from pathlib import Path
import shutil

import pytest

from poc.ml.realdata.pipeline import verify_freeze
from poc.ml.realdata.private_evaluator import evaluate_private

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / 'poc/reports/phase2/ml_run_001'


def copied(tmp_path, source='bgl_2k'):
    folder = tmp_path / source
    shutil.copytree(RUN / source, folder)
    return folder


def replace_predictions(folder, mutate, *, rehash=True):
    path = folder / 'holdout_predictions.json'
    rows = json.loads(path.read_text())
    mutate(rows)
    path.write_text(json.dumps(rows), encoding='utf-8')
    if rehash:
        ip = folder / 'integrity.json'
        integrity = json.loads(ip.read_text())
        integrity['holdout_predictions_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
        ip.write_text(json.dumps(integrity), encoding='utf-8')


def test_original_freezes_are_valid():
    for source in ('bgl_2k', 'nab_speed_7578'):
        assert verify_freeze(RUN / source)['source_id'] == source


def test_hash_corruption_rejected(tmp_path):
    folder = copied(tmp_path)
    replace_predictions(folder, lambda r: r[0].update(flagged=not r[0]['flagged']), rehash=False)
    with pytest.raises(ValueError, match='sha256'):
        verify_freeze(folder)


@pytest.mark.parametrize('case', ['duplicate_id', 'missing_id', 'extra_id', 'extra_top_field', 'nan_score'])
def test_existing_rejection_controls(tmp_path, case):
    folder = copied(tmp_path)
    def mutate(rows):
        if case == 'duplicate_id':
            rows[0]['unit_id'] = rows[1]['unit_id']
        elif case == 'missing_id':
            rows.pop()
        elif case == 'extra_id':
            rows.append(dict(rows[0], unit_id='bgl_2k:999999'))
        elif case == 'extra_top_field':
            rows[0]['truth'] = 1
        else:
            rows[0]['components']['baseline']['score'] = float('nan')
    replace_predictions(folder, mutate)
    with pytest.raises(ValueError):
        verify_freeze(folder)


@pytest.mark.parametrize('case', ['nan_threshold', 'wrong_comparator', 'nested_truth', 'missing_component', 'aggregate_flag', 'wrong_source', 'wrong_provenance', 'threshold_drift', 'boolean_component_flag'])
def test_semantic_integrity_must_fail_closed(tmp_path, case):
    folder = copied(tmp_path)
    def mutate(rows):
        r = rows[0]
        c = r['components']['baseline']
        if case == 'nan_threshold':
            c.update(threshold=float('nan'), flagged=False)
        elif case == 'wrong_comparator':
            c['comparator'] = '>='
        elif case == 'nested_truth':
            c['truth'] = 1
        elif case == 'missing_component':
            r['components'].pop('iforest')
        elif case == 'aggregate_flag':
            r['flagged'] = not r['flagged']
        elif case == 'wrong_source':
            r['source_id'] = 'nab_speed_7578'
        elif case == 'wrong_provenance':
            r['provenance']['file_sha256'] = '0' * 64
        elif case == 'threshold_drift':
            c.update(threshold=c['score'] + 1, flagged=False)
        else:
            c['flagged'] = int(c['flagged'])
    replace_predictions(folder, mutate)
    with pytest.raises(ValueError):
        verify_freeze(folder)


def test_train_holdout_overlap_must_be_rejected(tmp_path):
    folder = copied(tmp_path)
    path = folder / 'freeze.json'
    manifest = json.loads(path.read_text())
    manifest['split_ids']['train'][0] = manifest['split_ids']['holdout'][0]
    path.write_text(json.dumps(manifest))
    ip = folder / 'integrity.json'
    integrity = json.loads(ip.read_text())
    integrity['freeze_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    ip.write_text(json.dumps(integrity))
    with pytest.raises(ValueError):
        verify_freeze(folder)


def test_nab_rejected_before_any_label_read(tmp_path, monkeypatch):
    private = ROOT / '.phase2-evaluation-private'
    private.mkdir(exist_ok=True)
    labels = private / 'qa_nab_unread_sentinel.txt'
    # Deliberately not labels: must never be parsed, converted, or scored.
    labels.write_text('NAB QA rejection sentinel; contains no annotations.\n')
    folder = copied(tmp_path, 'nab_speed_7578')
    original = Path.read_text
    def guarded(self, *args, **kwargs):
        if self.resolve() == labels.resolve():
            raise AssertionError('NAB labels must not be read before protocol approval')
        return original(self, *args, **kwargs)
    monkeypatch.setattr(Path, 'read_text', guarded)
    release = ROOT / 'poc/reports/phase2/qa_holdout' / ('qa_nab_must_not_exist_' + tmp_path.name + '.json')
    with pytest.raises(ValueError, match='window matching protocol not approved'):
        evaluate_private(folder, labels, release, custodian_root=private)
    assert not release.exists()
