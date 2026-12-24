"""W08 local, label-free identity and producer/consumer boundary checks.

Never import or invoke the private evaluator or development label join here.
"""
import hashlib
import json
from pathlib import Path

import pytest

from poc.ingestion.public_real import convert_registry_source
from poc.ml.realdata.pipeline import load_records, train_and_freeze, verify_freeze
from poc.backend.real_public import FREEZE

ROOT = Path(__file__).resolve().parents[1]
ANCHORS = {
    'bgl_2k': ('32fabe0da57f4ab61f2c01b7b8bd949ed75d6a6d8d447d672cad0773833a140f',
               'fecad925573514b99d077303c3c9a93c268c37113425aadd7aaa4fb2e3d8cbfc',
               '9dc932312d1c4933028b4e652261404dd47692f2f15de20a6fdecf50fb87af05', 2000),
    'nab_speed_7578': ('711d75b8a87c960464bf84ce5a76511f1008696584badb92c45188b82abaef24',
                       '76049307f283a214626c4b637d7dbcaa83117b91a3e2017ec30e91e8df7f8caa',
                       '7b3da37a6b60175b526eee985b9725c7e024ca1eba74a80b3553e290fd9a7ce8', 1127),
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize('source', tuple(ANCHORS))
def test_w08_original_and_new_freeze_anchors_and_serving_pin(source):
    old, new, prediction, _ = ANCHORS[source]
    assert FREEZE[source] == (old, prediction)  # no automatic run002 migration
    for run, freeze in (('ml_run_001', old), ('ml_run_002', new)):
        folder = ROOT / 'reports' / 'phase2' / run / source
        assert digest(folder / 'freeze.json') == freeze
        assert digest(folder / 'holdout_predictions.json') == prediction
        manifest = verify_freeze(folder, root=ROOT, trusted_freeze_sha256=freeze,
                                 trusted_predictions_sha256=prediction)
        assert manifest['evaluation_status'] == 'QA_ONLY_FINAL_HOLDOUT_NOT_SCORED'
        assert manifest['canonical_complete'] is False


@pytest.mark.parametrize('source', tuple(ANCHORS))
def test_w08_ml_producer_to_ingestion_contract(source):
    _, _, _, expected = ANCHORS[source]
    ml_rows = load_records(source, ROOT)
    ingestion = convert_registry_source(source, ROOT)
    assert len(ml_rows) == len(ingestion.records) == expected
    assert ingestion.counts == {'input': expected, 'accepted': expected,
                                'quarantined': 0, 'skipped': 0, 'duplicates': 0}
    by_locator = {r['source_locator']: r for r in ingestion.records}
    assert len(by_locator) == expected
    for row in ml_rows:
        staged = by_locator[row['provenance']['locator']]
        assert staged['source_id'] == row['source_id'] == source
        assert staged['source_kind'] == 'PUBLIC_REAL'
        assert staged['stream'] == row['source_kind']
        assert staged['source_file_sha256'] == row['provenance']['file_sha256']
        if source == 'bgl_2k':
            assert staged['message_redacted']
        else:
            assert staged['value'] == row['value']
        assert 'label' not in row and 'label' not in staged
        if source == 'nab_speed_7578':
            assert staged['event_time'] is None
            assert staged['timezone_status'] == 'unknown'
            assert staged['unit'] is None
            assert set(staged['quality_flags']) == {'timestamp-without-timezone', 'unit-unknown'}


def test_w08_fresh_label_free_development_reproduction(tmp_path):
    results = train_and_freeze(ROOT, tmp_path / 'w08_new_run')
    for source, (_, new, prediction, _) in ANCHORS.items():
        folder = tmp_path / 'w08_new_run' / source
        assert digest(folder / 'freeze.json') == new
        assert digest(folder / 'holdout_predictions.json') == prediction
        manifest = verify_freeze(folder, root=ROOT, trusted_freeze_sha256=new,
                                 trusted_predictions_sha256=prediction)
        assert len(json.loads((folder / 'validation_predictions.json').read_text())) == len(manifest['split_ids']['validation'])
        assert results[source]['precision'] is None
        assert results[source]['f1'] is None
        for name in ('holdout_predictions.json', 'validation_predictions.json'):
            rows = json.loads((folder / name).read_text())
            assert all(set(r) == {'unit_id', 'source_id', 'stream', 'event_time', 'provenance',
                                  'components', 'flagged', 'canonical_complete', 'contract_version'} for r in rows)
