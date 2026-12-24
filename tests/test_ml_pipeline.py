"""Synthetic-only PoC contract tests; no private evaluation or production claims."""
import json
import math
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from poc.ml.pipeline import run_demo, fit_detectors, predict, evaluate_predictions


def test_demo_group_disjoint_and_report_separate_models():
    report = run_demo()
    assert report['data_kind'] == 'SYNTHETIC'
    assert report['canonical_complete'] is False
    groups = report['split_groups']
    assert not (set(groups['train']) & set(groups['validation']))
    assert not (set(groups['train']) & set(groups['test']))
    assert not (set(groups['validation']) & set(groups['test']))
    assert set(report['results']) == {'iforest', 'median_mad', 'static_gt_60'}
    assert all(result['support'] == 256 for result in report['results'].values())
    json.dumps(report, allow_nan=False)


def test_serving_rejects_private_label_and_schema_and_nonfinite():
    artifact = fit_detectors([{'unit_id': f't{i}', 'value': float(i)} for i in range(8)],
                             [{'unit_id': f'v{i}', 'value': float(i)} for i in range(8, 12)])
    for row in ({'unit_id': 'x', 'value': 1.0, 'target': 1},
                {'unit_id': 'x', 'value': 1.0, 'extra': 9},
                {'unit_id': 'x', 'value': float('nan')},
                {'unit_id': 'x', 'value': True}):
        with pytest.raises(ValueError):
            predict(artifact, [row])
    result = predict(artifact, [{'unit_id': 'x', 'value': 8.0}])
    assert 'target' not in str(result)
    assert result[0]['components']['iforest']['comparator'] == '>'
    assert result[0]['components']['median_mad']['comparator'] == '>'
    assert result[0]['components']['iforest']['score_direction'] == 'higher_is_more_anomalous'


def test_validation_only_calibration_and_no_train_test_overlap():
    train = [{'unit_id': f't{i}', 'value': float(i)} for i in range(8)]
    val = [{'unit_id': f'v{i}', 'value': float(i)} for i in range(8, 12)]
    artifact = fit_detectors(train, val)
    assert fit_detectors(train, val)['if_threshold'] == artifact['if_threshold']
    with pytest.raises(ValueError):
        fit_detectors(train, val + [train[0]])
    with pytest.raises(ValueError):
        fit_detectors(train, [{'unit_id': 'v', 'value': 1.0, 'target': 1}])


def test_rule_equality_and_hybrid_keeps_independent_components():
    train = [{'unit_id': f't{i}', 'value': 50.0} for i in range(8)]
    val = [{'unit_id': f'v{i}', 'value': 50.0} for i in range(4)]
    artifact = fit_detectors(train, val)
    assert artifact['mad_zero_policy'] == 'unit_scale'
    result = predict(artifact, [{'unit_id': 'eq', 'value': 60.0}])[0]
    assert result['components']['rule']['comparator'] == '>='
    assert result['components']['rule']['flagged'] is True
    assert result['flagged'] is True
    assert 'score' not in result and 'threshold' not in result
    assert result['canonical_complete'] is False


def test_public_export_sanitized_and_separate_from_evaluator():
    from poc.ml import serving
    assert 'pipeline' not in serving.__dict__
    out = pathlib.Path(serving.__file__).resolve().parent / 'public' / 'anomalies.json'
    serving.export_public(out)
    payload = json.loads(out.read_text(encoding='utf-8'))
    assert len(payload['items']) == 24
    assert [item['unit_id'] for item in payload['items']] == [f'{stream}-test-{i:02d}' for stream in ('log', 'metric') for i in range(12)]
    assert {item['stream'] for item in payload['items']} == {'log', 'metric'}
    assert payload['data_kind'] == 'SYNTHETIC'
    assert payload['canonical_complete'] is False
    assert all(set(item) == {'unit_id', 'stream', 'flagged', 'event_time',
                             'components', 'evidence_refs', 'reason',
                             'canonical_complete', 'contract_version'}
               for item in payload['items'])
    assert all(set(item['components']) == {'iforest', 'rule'} for item in payload['items'])
    forbidden = ('target', 'truth', 'label', 'evaluation', 'precision', 'recall')
    assert not any(word in out.read_text(encoding='utf-8').lower() for word in forbidden)
    assert all(item['flagged'] == (item['components']['iforest']['flagged'] or
                                   item['components']['rule']['flagged']) for item in payload['items'])


def test_separate_synthetic_window_evaluation_is_not_private_holdout():
    from poc.ml.pipeline import run_window_demo
    report = run_window_demo()
    assert report['data_kind'] == 'SYNTHETIC'
    assert report['evaluation_kind'] == 'SAME_PROCESS_EXPLORATORY'
    assert set(report['streams']) == {'log', 'metric'}
    assert all(set(report['streams'][s]) == {'iforest', 'rule', 'hybrid_or', 'baseline'} for s in ('log', 'metric'))
    assert all(v['support'] == 12 for group in report['streams'].values() for v in group.values())


def test_equality_comparator_and_exact_coverage():
    predictions = [{'unit_id': 'a', 'score': 0.5}, {'unit_id': 'b', 'score': 0.6}]
    report = evaluate_predictions(['b', 'a'], [1, 0], predictions, 0.5)
    assert (report['tp'], report['tn'], report['fp'], report['fn']) == (1, 1, 0, 0)
    assert report['comparator'] == '>'
    for bad in (predictions[:1], predictions + [predictions[0]],
                [{'unit_id': 'a', 'score': math.inf}, predictions[1]]):
        with pytest.raises(ValueError):
            evaluate_predictions(['a', 'b'], [0, 1], bad, 0.5)
    for labels in ([False, 1], [0.0, 1], ['0', 1]):
        with pytest.raises(ValueError):
            evaluate_predictions(['a', 'b'], labels, predictions, 0.5)
