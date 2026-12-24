"""Synthetic-only point detector; based on Master Guide ch. 8/12/14 and
_work/master_research/experiments/data_ml/{dm_core,portable_tutorial}.py.
No operational labels are accepted by serving; private evaluator remains separate.
"""
import json
import math
from pathlib import Path

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.metrics import average_precision_score, roc_auc_score

CONTRACT_VERSION = 'mr-ta-dm-candidate-0.2.0'
SEED = 17


def _vectors(rows):
    if not rows:
        raise ValueError('nonempty rows required')
    seen = set()
    values = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'unit_id', 'value'}:
            raise ValueError('only unit_id and value are serving features')
        uid, v = row['unit_id'], row['value']
        if not isinstance(uid, str) or not uid or uid in seen:
            raise ValueError('invalid or duplicate unit_id')
        if isinstance(v, (bool, np.bool_)) or not isinstance(v, (int, float, np.integer, np.floating)) or not math.isfinite(v):
            raise ValueError('value must be finite numeric (not bool)')
        seen.add(uid)
        values.append(float(v))
    return np.asarray(values, dtype=float).reshape(-1, 1)


def fit_detectors(train, validation):
    """Fit reference on train only and choose unlabelled validation quantiles."""
    x_train, x_val = _vectors(train), _vectors(validation)
    if set(r['unit_id'] for r in train) & set(r['unit_id'] for r in validation):
        raise ValueError('train/validation ID overlap')
    median = float(np.median(x_train))
    mad = float(np.median(np.abs(x_train - median)))
    # Predeclared MAD=0 fallback: unit scale, not silent epsilon.
    scale = mad if mad > 0 else 1.0
    model = IsolationForest(n_estimators=64, max_samples=min(128, len(train)),
                            random_state=SEED, n_jobs=1, contamination='auto')
    model.fit(x_train)
    return {
        'model': model, 'median': median, 'mad': mad, 'scale': scale,
        'mad_zero_policy': 'unit_scale' if mad == 0 else 'mad',
        'if_threshold': float(np.quantile(-model.score_samples(x_val), .95)),
        'median_threshold': float(np.quantile(np.abs(x_val.ravel() - median) / scale, .95)),
        'feature_names': ['value'], 'seed': SEED, 'contract_version': CONTRACT_VERSION,
    }


def predict(artifact, rows):
    """Sanitized features only; returns distinct IF/stat/rule components, never truth."""
    x = _vectors(rows)
    scores = -artifact['model'].score_samples(x)
    deviations = np.abs(x.ravel() - artifact['median']) / artifact['scale']
    result = []
    for row, if_score, deviation in zip(rows, scores, deviations):
        value = float(row['value'])
        components = {
            'iforest': _component(float(if_score), artifact['if_threshold'], '>'),
            'median_mad': _component(float(deviation), artifact['median_threshold'], '>'),
            'rule': _component(value, 60.0, '>='),
        }
        result.append({
            'contract_version': CONTRACT_VERSION, 'canonical_complete': False,
            'unit_id': row['unit_id'], 'unit_kind': 'point', 'method': 'hybrid_or',
            'components': components,
            'flagged': components['iforest']['flagged'] or components['rule']['flagged'],
        })
    return result


def _component(score, threshold, comparator):
    if not math.isfinite(score) or not math.isfinite(threshold):
        raise ValueError('nonfinite score or threshold')
    return {'score': score, 'score_direction': 'higher_is_more_anomalous',
            'threshold': float(threshold), 'comparator': comparator,
            'flagged': bool(score > threshold if comparator == '>' else score >= threshold)}


def evaluate_predictions(truth_ids, truth, predictions, threshold):
    """Local synthetic evaluation only; strict original types and exact ID coverage.

    Adapted from research dm_core.evaluate: match IDs, not row positions; no
    private labels may enter predict() or an operational payload.
    """
    y = np.asarray(truth, dtype=object)
    if y.ndim != 1 or not len(y) or any(isinstance(v, (bool, np.bool_)) or
         not isinstance(v, (int, np.integer)) or v not in (0, 1) for v in y):
        raise ValueError('truth must be nonempty 1-D integer 0/1')
    if len(truth_ids) != len(y) or len(set(truth_ids)) != len(truth_ids):
        raise ValueError('invalid truth IDs')
    if not math.isfinite(threshold):
        raise ValueError('invalid threshold')
    ids = [p['unit_id'] for p in predictions]
    if len(set(ids)) != len(ids) or len(ids) != len(truth_ids) or set(ids) != set(truth_ids):
        raise ValueError('prediction ID coverage/uniqueness mismatch')
    by_id = {}
    for p in predictions:
        if set(p) != {'unit_id', 'score'} or isinstance(p['score'], bool) or not isinstance(p['score'], (int, float, np.integer, np.floating)) or not math.isfinite(p['score']):
            raise ValueError('invalid prediction score/schema')
        by_id[p['unit_id']] = p['score']
    s = np.asarray([by_id[i] for i in truth_ids], dtype=float)
    y = y.astype(int)
    flag = s > threshold
    tp = int(np.sum((y == 1) & flag))
    fp = int(np.sum((y == 0) & flag))
    tn = int(np.sum((y == 0) & ~flag))
    fn = int(np.sum((y == 1) & ~flag))
    div = lambda n, d: n / d if d else None
    return {'tp': tp, 'fp': fp, 'tn': tn, 'fn': fn,
            'precision': div(tp, tp + fp), 'recall': div(tp, tp + fn),
            'f1': div(2 * tp, 2 * tp + fp + fn), 'accuracy': div(tp + tn, len(y)),
            'fpr': div(fp, fp + tn), 'fnr': div(fn, fn + tp),
            'average_precision': float(average_precision_score(y, s)) if y.sum() else None,
            'roc_auc': float(roc_auc_score(y, s)) if len(set(y)) == 2 else None,
            'support': len(y), 'threshold': float(threshold), 'comparator': '>'}


def run_demo():
    """Seeded synthetic tutorial; test labels visible in this process, NOT blind."""
    rng = np.random.default_rng(SEED)
    groups = {'train': list(range(12)), 'validation': list(range(12, 16)),
              'test': list(range(16, 20))}
    rows = {}
    labels = {}
    for group in range(20):
        values = rng.normal(50, 2, 64)
        if group >= 12:
            values[40:44] += 15
        for point, value in enumerate(values):
            uid = f'g{group:02}-p{point:02}'
            rows[uid] = {'unit_id': uid, 'value': float(value)}
            labels[uid] = int(group >= 12 and 40 <= point < 44)
    split = {name: [rows[f'g{group:02}-p{point:02}'] for group in gs
                    for point in range(64)] for name, gs in groups.items()}
    artifact = fit_detectors(split['train'], split['validation'])
    scored = predict(artifact, split['test'])
    ids = [r['unit_id'] for r in split['test']]
    truth = [labels[uid] for uid in ids]
    def evaluate_component(name, threshold):
        return evaluate_predictions(ids, truth,
            [{'unit_id': p['unit_id'], 'score': p['components'][name]['score']}
             for p in scored], threshold)
    return {
        'data_kind': 'SYNTHETIC', 'evaluation_kind': 'SAME_PROCESS_EXPLORATORY',
        'production_evaluation': False, 'canonical_complete': False,
        'claim': 'synthetic point tutorial; no blind holdout or real-network performance',
        'contract_version': CONTRACT_VERSION, 'score_direction': 'higher_is_more_anomalous',
        'seed': SEED, 'feature_names': ['value'], 'split_groups': groups,
        'threshold_selection': 'unlabelled validation score 95th percentile (fixed before synthetic test)',
        'mad_zero_policy': artifact['mad_zero_policy'],
        'results': {
            'iforest': evaluate_component('iforest', artifact['if_threshold']),
            'median_mad': evaluate_component('median_mad', artifact['median_threshold']),
            'static_gt_60': evaluate_predictions(ids, truth,
                [{'unit_id': r['unit_id'], 'score': r['value']} for r in split['test']], 60.0),
        },
    }


def run_window_demo():
    """Evaluate the existing walkthrough synthetic recipe, in the evaluation module only.

    Same process generates target from fixture indices: no independent holdout.
    Operational serving/export imports neither this function nor these labels.
    """
    from poc.ml import serving

    results = {}
    for stream in ('log', 'metric'):
        x, rule_threshold = serving._tutorial_vectors(stream)
        train, validation, test = x[:48], x[48:66], x[66:]
        model = IsolationForest(n_estimators=32, max_samples='auto', random_state=7,
                                contamination='auto').fit(train)
        threshold = float(np.quantile(-model.score_samples(validation), .95))
        baseline_threshold = float(np.quantile(train[:, 0], .95))
        ids = [f'{stream}-test-{i:02}' for i in range(len(test))]
        # Synthetic fixture's explicit target recipe; never exported as serving docs.
        truth = [int(i >= 8) for i in range(len(test))]
        if_scores = -model.score_samples(test)
        if_flags = if_scores > threshold
        rule_flags = test[:, 0] >= rule_threshold
        def measure(values, cutoff):
            return evaluate_predictions(ids, truth,
                [{'unit_id': uid, 'score': float(score)} for uid, score in zip(ids, values)], cutoff)
        results[stream] = {
            'iforest': measure(if_scores, threshold),
            'baseline': measure(test[:, 0], baseline_threshold),
            'rule': measure(rule_flags.astype(int), .5),
            'hybrid_or': measure((if_flags | rule_flags).astype(int), .5),
        }
    return {'data_kind': 'SYNTHETIC', 'evaluation_kind': 'SAME_PROCESS_EXPLORATORY',
            'production_evaluation': False, 'canonical_complete': False,
            'contract_version': CONTRACT_VERSION, 'seed': 7,
            'split_rows': {'train': 48, 'validation': 18, 'test': 12},
            'limitations': 'walkthrough-like fixtures; labels same process; no private holdout, no source-rights or production certification',
            'streams': results}


if __name__ == '__main__':
    print(json.dumps(run_demo(), indent=2, allow_nan=False))
