"""Public-only metric scoring and export. No evaluator/labels imported or served.

Synthetic reference adapted from research portable_tutorial.py (seed 17). This
is educational same-process data, not production or private holdout evidence.
"""
import argparse
import json
import math
from pathlib import Path

import numpy as np
from sklearn.ensemble import IsolationForest

CONTRACT_VERSION = 'mr-ta-dm-candidate-0.2.0'
SEED = 17


def _vectors(rows):
    if not rows:
        raise ValueError('nonempty rows required')
    seen, values = set(), []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'unit_id', 'value'}:
            raise ValueError('only unit_id and value allowed')
        uid, v = row['unit_id'], row['value']
        if not isinstance(uid, str) or not uid or uid in seen:
            raise ValueError('invalid or duplicate unit_id')
        if isinstance(v, (bool, np.bool_)) or not isinstance(v, (int, float, np.integer, np.floating)) or not math.isfinite(v):
            raise ValueError('value must be finite numeric')
        seen.add(uid)
        values.append(float(v))
    return np.asarray(values, dtype=float).reshape(-1, 1)


def fit_detectors(train, validation):
    x_train, x_val = _vectors(train), _vectors(validation)
    if {r['unit_id'] for r in train} & {r['unit_id'] for r in validation}:
        raise ValueError('train/validation ID overlap')
    median = float(np.median(x_train))
    mad = float(np.median(abs(x_train - median)))
    scale = mad if mad > 0 else 1.0  # predeclared MAD=0 unit-scale fallback
    model = IsolationForest(n_estimators=64, max_samples=min(128, len(train)),
                            random_state=SEED, n_jobs=1, contamination='auto')
    model.fit(x_train)
    return {'model': model, 'median': median, 'mad': mad, 'scale': scale,
            'mad_zero_policy': 'unit_scale' if mad == 0 else 'mad',
            'if_threshold': float(np.quantile(-model.score_samples(x_val), .95)),
            'median_threshold': float(np.quantile(abs(x_val.ravel() - median) / scale, .95)),
            'feature_names': ['value'], 'seed': SEED, 'contract_version': CONTRACT_VERSION}


def _component(score, threshold, comparator):
    if not math.isfinite(score) or not math.isfinite(threshold):
        raise ValueError('nonfinite score or threshold')
    return {'score': float(score), 'score_direction': 'higher_is_more_anomalous',
            'threshold': float(threshold), 'comparator': comparator,
            'flagged': bool(score > threshold if comparator == '>' else score >= threshold)}


def predict(artifact, rows):
    x = _vectors(rows)
    scores = -artifact['model'].score_samples(x)
    deviations = abs(x.ravel() - artifact['median']) / artifact['scale']
    out = []
    for row, score, deviation in zip(rows, scores, deviations):
        components = {'iforest': _component(score, artifact['if_threshold'], '>'),
                      'median_mad': _component(deviation, artifact['median_threshold'], '>'),
                      'rule': _component(row['value'], 60.0, '>=')}
        out.append({'unit_id': row['unit_id'], 'unit_kind': 'point',
                    'contract_version': CONTRACT_VERSION, 'canonical_complete': False,
                    'method': 'hybrid_or', 'components': components,
                    'flagged': components['iforest']['flagged'] or components['rule']['flagged']})
    return out


def synthetic_split():
    """Generate only sanitized feature rows; anomaly targets never exist here."""
    rng = np.random.default_rng(SEED)
    groups = {'train': list(range(12)), 'validation': list(range(12, 16)),
              'test': list(range(16, 20))}
    split = {name: [] for name in groups}
    for group in range(20):
        values = rng.normal(50, 2, 64)
        if group >= 12:
            values[40:44] += 15
        name = next(k for k, v in groups.items() if group in v)
        split[name].extend({'unit_id': f'g{group:02}-p{i:02}', 'value': float(v)}
                           for i, v in enumerate(values))
    return split


def _tutorial_vectors(stream):
    """Walkthrough fixture feature recipe, without importing its evaluator/labels."""
    if stream == 'log':
        counts = [i % 3 for i in range(48)] + [i % 3 for i in range(18)] + [0, 1, 0, 2, 1, 0, 2, 1, 6, 7, 8, 9]
        return np.asarray([[n, n / 10] for n in counts], dtype=float), 5.0
    if stream == 'metric':
        rng = np.random.default_rng(7)
        windows = [(85 if i >= 74 else 30) + rng.normal(0, 1, 10) for i in range(78)]
        return np.asarray([[np.mean(w), np.std(w)] for w in windows]), 70.0
    raise ValueError('unknown stream')


def export_public(path):
    """Write only sanitized log/metric docs; evaluated truth is never loaded."""
    path = Path(path)
    if path.name != 'anomalies.json' or path.parent.resolve() != (Path(__file__).resolve().parent / 'public').resolve():
        raise ValueError('export path must be poc/ml/public/anomalies.json')
    docs = []
    for stream in ('log', 'metric'):
        x, rule_threshold = _tutorial_vectors(stream)
        if x.shape != (78, 2) or not np.isfinite(x).all():
            raise ValueError('invalid synthetic feature shape')
        # Window split first; only train fit and validation threshold, no test tuning.
        model = IsolationForest(n_estimators=32, max_samples='auto', random_state=7,
                                contamination='auto').fit(x[:48])
        threshold = float(np.quantile(-model.score_samples(x[48:66]), .95))
        for i, (row, score) in enumerate(zip(x[66:], -model.score_samples(x[66:]))):
            ic = _component(score, threshold, '>')
            rc = {'observed': float(row[0]), 'threshold': rule_threshold,
                  'comparator': '>=', 'flagged': bool(row[0] >= rule_threshold)}
            uid = f'{stream}-test-{i:02d}'
            docs.append({'unit_id': uid, 'stream': stream,
                         'event_time': f'2026-01-01T01:{6 + i:02}:00+00:00',
                         'flagged': bool(ic['flagged'] or rc['flagged']),
                         'components': {'iforest': ic, 'rule': rc},
                         'evidence_refs': [uid + '-source'],
                         'reason': 'synthetic window; IF/rule component flags only',
                         'canonical_complete': False, 'contract_version': CONTRACT_VERSION})
    payload = {'data_kind': 'SYNTHETIC', 'canonical_complete': False, 'items': docs}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    return path


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Export sanitized synthetic metric docs only')
    parser.add_argument('--output', default=str(Path(__file__).resolve().parent / 'public' / 'anomalies.json'))
    args = parser.parse_args()
    print(export_public(args.output))
