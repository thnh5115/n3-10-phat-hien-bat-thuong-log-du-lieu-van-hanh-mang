"""ML-owner regression controls; synthetic mutations only, never read holdout truth."""
import hashlib
import json
from pathlib import Path
import shutil

import pytest

from poc.ml.realdata.pipeline import verify_freeze
from poc.ml.realdata.private_evaluator import evaluate_private

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / 'poc/reports/phase2/ml_run_001'


def clone(tmp_path, source='bgl_2k'):
    target = tmp_path / source
    shutil.copytree(RUN / source, target)
    return target


def mutate_manifest(folder, callback):
    path = folder / 'freeze.json'
    manifest = json.loads(path.read_text())
    callback(manifest)
    path.write_text(json.dumps(manifest))
    integrity = folder / 'integrity.json'
    value = json.loads(integrity.read_text())
    value['freeze_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    integrity.write_text(json.dumps(value))


@pytest.mark.parametrize('change', [
    lambda m: m['thresholds'].__setitem__('baseline', float('nan')),
    lambda m: m['comparators'].__setitem__('iforest', '>='),
    lambda m: m['split_ids']['validation'].append(m['split_ids']['train'][0]),
    lambda m: m['split_ids']['train'].pop(),
    lambda m: m.__setitem__('source_sha256', '0' * 64),
    lambda m: m.__setitem__('code_sha256', '0' * 64),
])
def test_self_rehashed_manifest_cannot_redefine_contract(tmp_path, change):
    folder = clone(tmp_path)
    mutate_manifest(folder, change)
    with pytest.raises(ValueError):
        verify_freeze(folder)


def test_new_code_run_requires_independent_handoff_before_label_read(tmp_path, monkeypatch):
    folder = ROOT / 'poc/reports/phase2/ml_run_002/bgl_2k'
    private = ROOT / '.phase2-evaluation-private'
    private.mkdir(exist_ok=True)
    sentinel = private / 'ml_fix_unread_sentinel.txt'
    sentinel.write_text('not labels\n')
    original = Path.read_text
    def guarded(self, *args, **kwargs):
        if self.resolve() == sentinel.resolve():
            raise AssertionError('label read before independent handoff')
        return original(self, *args, **kwargs)
    monkeypatch.setattr(Path, 'read_text', guarded)
    release = ROOT / 'poc/reports/phase2/qa_holdout/ml_fix_must_not_exist.json'
    with pytest.raises(ValueError, match='independent QA freeze and prediction anchors'):
        evaluate_private(folder, sentinel, release, custodian_root=private)
    assert not release.exists()


@pytest.mark.parametrize('target', ['poc/ml/public/qa_release.json', 'poc/backend/qa_release.json',
                                    'poc/reports/phase2/ml_run_001/bgl_2k/qa_release.json'])
def test_public_release_rejected_before_any_label_read(tmp_path, monkeypatch, target):
    folder = clone(tmp_path)
    private = ROOT / '.phase2-evaluation-private'
    private.mkdir(exist_ok=True)
    sentinel = private / 'ml_fix_unread_sentinel.txt'
    sentinel.write_text('not labels\n')
    original = Path.read_text
    def guarded(self, *args, **kwargs):
        if self.resolve() == sentinel.resolve():
            raise AssertionError('label read happened before release path validation')
        return original(self, *args, **kwargs)
    monkeypatch.setattr(Path, 'read_text', guarded)
    release = ROOT / target
    with pytest.raises(ValueError, match='release'):
        evaluate_private(folder, sentinel, release, custodian_root=private)
    assert not release.exists()
