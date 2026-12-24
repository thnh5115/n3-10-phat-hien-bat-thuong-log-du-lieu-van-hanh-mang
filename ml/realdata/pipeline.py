"""Offline file-only public-real training, freeze then label-free holdout export.

No pickle/joblib is written or loaded. This module is never imported by API.
"""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sys
import time
import tracemalloc

import numpy as np
from sklearn.ensemble import IsolationForest
import sklearn

SEED = 17
CONTRACT = 'mr-ta-dm-candidate-0.2.0'
SOURCES = ('bgl_2k', 'nab_speed_7578')


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _write(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def _registry(root):
    return json.loads((root / 'data_registry/registry.json').read_text(encoding='utf-8'))['sources']


def load_records(source, root, expected_sha256=None):
    """Strict allowlisted reader; no label-bearing original field in envelope."""
    root = Path(root).resolve()
    if source not in SOURCES:
        raise ValueError('unknown source')
    entry = _registry(root)[source]
    path = (root / entry['file']).resolve()
    if not path.is_relative_to(root / 'datasets') or not path.is_file():
        raise ValueError('dataset missing/outside allowlist')
    data = path.read_bytes()
    digest = _sha(data)
    if digest != (expected_sha256 or entry['sha256']):
        raise ValueError('sha256 mismatch')
    rows = []
    if source == 'bgl_2k':
        for lineno, line in enumerate(data.decode('utf-8').splitlines(), 1):
            # BGL format: label epoch date node localtime node RAS component severity message.
            fields = line.split(' ', 9)
            if len(fields) != 10 or fields[0] == '' or not fields[1].isdigit():
                raise ValueError(f'bad BGL line {lineno}')
            timestamp = datetime.fromtimestamp(int(fields[1]), timezone.utc).isoformat()
            host, service, severity, message = fields[3], fields[7], fields[8], fields[9]
            rows.append(_envelope(source, 'log', lineno, timestamp, host, service, severity,
                                  message, None, None, digest))
    else:
        import io
        reader = csv.DictReader(io.StringIO(data.decode('utf-8')))
        if reader.fieldnames != ['timestamp', 'value']:
            raise ValueError('unexpected metric columns')
        for lineno, row in enumerate(reader, 2):
            if set(row) != {'timestamp', 'value'}:
                raise ValueError(f'bad metric line {lineno}')
            timestamp = datetime.strptime(row['timestamp'], '%Y-%m-%d %H:%M:%S').isoformat()
            value = float(row['value'])
            if not math.isfinite(value):
                raise ValueError(f'nonfinite metric line {lineno}')
            rows.append(_envelope(source, 'metric', lineno, timestamp, None, 'MnDOT traffic sensor',
                                  None, None, 'speed_7578', value, digest))
    if len(rows) != entry['rows'] or len({r['record_id'] for r in rows}) != len(rows):
        raise ValueError('row count/ID audit failed')
    return rows


def _envelope(source, kind, lineno, timestamp, host, service, severity, message, name, value, digest):
    return {'source_id': source, 'source_kind': kind, 'record_id': f'{source}:{lineno}',
            'timestamp': timestamp, 'host': host, 'service': service, 'severity': severity,
            'message': message, 'metric_name': name, 'value': value,
            'provenance': {'file_sha256': digest, 'locator': f'line:{lineno}'}}


def split_records(records):
    """Assign whole calendar-day groups chronologically before feature construction."""
    if not records or len({r['record_id'] for r in records}) != len(records):
        raise ValueError('duplicate/empty records')
    ordered = sorted(records, key=lambda r: (r['timestamp'], r['record_id']))
    groups = sorted({r['timestamp'][:10] for r in ordered})
    if len(groups) < 3:
        raise ValueError('at least three distinct calendar days required')
    n = len(groups)
    cut1, cut2 = max(1, int(n * .6)), max(2, int(n * .8))
    cut2 = min(cut2, n - 1)
    membership = {day: ('train' if i < cut1 else 'validation' if i < cut2 else 'holdout')
                  for i, day in enumerate(groups)}
    split = {name: [r['record_id'] for r in ordered if membership[r['timestamp'][:10]] == name]
             for name in ('train', 'validation', 'holdout')}
    if any(not v for v in split.values()) or sum(map(len, split.values())) != len(records):
        raise ValueError('invalid chronological split')
    return split


def _features(rows, kind):
    # No severity, host, source-path, local-time, labels or look-ahead feature.
    if kind == 'log':
        return np.asarray([[len(r['message']), len(r['message'].split())] for r in rows], dtype=float)
    return np.asarray([[r['value']] for r in rows], dtype=float)


def _model_descriptor(model):
    # Stable fitted tree state fingerprint; no executable model serialization.
    trees = [{'feature': t.tree_.feature.tolist(), 'threshold': t.tree_.threshold.tolist(),
              'children_left': t.tree_.children_left.tolist(), 'children_right': t.tree_.children_right.tolist(),
              'n_node_samples': t.tree_.n_node_samples.tolist()}
             for t in model.estimators_]
    return _sha(_canonical(trees))


def _score(rows, kind, med, scale, model, thresholds):
    x = _features(rows, kind)
    baseline = np.max(np.abs(x - med) / scale, axis=1)
    if_scores = -model.score_samples(x)
    out = []
    for r, b, s in zip(rows, baseline, if_scores):
        if not math.isfinite(float(b)) or not math.isfinite(float(s)):
            raise ValueError('nonfinite score')
        components = {'baseline': {'score': float(b), 'threshold': thresholds['baseline'], 'comparator': '>', 'flagged': bool(b > thresholds['baseline'])},
                      'iforest': {'score': float(s), 'threshold': thresholds['iforest'], 'comparator': '>', 'flagged': bool(s > thresholds['iforest'])}}
        out.append({'unit_id': r['record_id'], 'source_id': r['source_id'], 'stream': kind,
                    'event_time': r['timestamp'], 'provenance': r['provenance'],
                    'components': components, 'flagged': bool(components['baseline']['flagged'] or components['iforest']['flagged']),
                    'canonical_complete': False, 'contract_version': CONTRACT})
    return out


def train_and_freeze(root, output):
    root, output = Path(root).resolve(), Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    results = {}
    for source in SOURCES:
        started = time.perf_counter()
        tracemalloc.start()
        records = load_records(source, root)
        split = split_records(records)  # split IDs and group days before any features
        by_id = {r['record_id']: r for r in records}
        kind = by_id[split['train'][0]]['source_kind']
        train, val = ([by_id[i] for i in split[k]] for k in ('train', 'validation'))
        x_train, x_val = _features(train, kind), _features(val, kind)
        med = np.median(x_train, axis=0)
        mad = np.median(abs(x_train - med), axis=0)
        scale = np.where(mad > 0, mad, 1.0)
        model = IsolationForest(n_estimators=64, max_samples=min(128, len(train)),
                                random_state=SEED, n_jobs=1, contamination='auto').fit(x_train)
        thresholds = {'baseline': float(np.quantile(np.max(abs(x_val - med) / scale, axis=1), .95)),
                      'iforest': float(np.quantile(-model.score_samples(x_val), .95))}
        folder = output / source
        if folder.exists() and any(folder.iterdir()):
            raise ValueError('freeze is immutable; choose empty output')
        folder.mkdir(exist_ok=True)
        manifest = {'source_id': source, 'data_kind': 'PUBLIC_REAL', 'canonical_complete': False,
                    'contract_version': CONTRACT, 'seed': SEED, 'source_sha256': records[0]['provenance']['file_sha256'],
                    'registry_sha256': _sha((root / 'data_registry/registry.json').read_bytes()),
                    'code_sha256': _sha(Path(__file__).read_bytes()), 'python': sys.version.split()[0],
                    'numpy': np.__version__, 'sklearn': sklearn.__version__, 'model_kind': 'IsolationForest',
                    'fitted_tree_state_sha256': _model_descriptor(model), 'model_serialization': 'none; no pickle loaded by serving',
                    'feature_names': ['message_length', 'token_count'] if kind == 'log' else ['value'],
                    'feature_exclusions': ['raw label', 'severity', 'host', 'timestamp', 'source path', 'future rows'],
                    'training_median': med.tolist(), 'training_mad': mad.tolist(), 'mad_zero_policy': 'unit_scale',
                    'threshold_selection': 'unlabeled validation 95th quantile', 'thresholds': thresholds,
                    'comparators': {'baseline': '>', 'iforest': '>'}, 'grouping': 'whole calendar day, sorted timestamp; 60/20/20 days',
                    'split_ids': split, 'eligible_holdout_ids_sha256': _sha(_canonical(split['holdout'])),
                    'evaluation_status': 'QA_ONLY_FINAL_HOLDOUT_NOT_SCORED',
                    'label_granularity': _registry(root)[source]['label_granularity'],
                    'claim': 'public benchmark accessible, not blind private and not VNPT performance'}
        _write(folder / 'freeze.json', manifest)  # freeze BEFORE any holdout prediction
        frozen_digest = _sha((folder / 'freeze.json').read_bytes())
        holdout = [by_id[i] for i in split['holdout']]
        predictions = _score(holdout, kind, med, scale, model, thresholds)
        _write(folder / 'holdout_predictions.json', predictions)
        validation_predictions = _score(val, kind, med, scale, model, thresholds)
        _write(folder / 'validation_predictions.json', validation_predictions)
        current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        integrity = {'freeze_sha256': frozen_digest, 'holdout_predictions_sha256': _sha((folder / 'holdout_predictions.json').read_bytes()),
                     'validation_predictions_sha256': _sha((folder / 'validation_predictions.json').read_bytes()),
                     'train_rows': len(train), 'validation_rows': len(val), 'holdout_rows': len(holdout),
                     'run_elapsed_seconds': time.perf_counter() - started, 'python_tracemalloc_peak_bytes': peak,
                     'note': 'tracemalloc tracks Python allocations, not native numpy/BLAS RSS; elapsed includes ingestion/training/scoring/I-O',
                     'precision': None, 'recall': None, 'f1': None, 'average_precision': None, 'fpr': None,
                     'metric_reason': 'no authorized development labels joined; final holdout QA-only'}
        _write(folder / 'integrity.json', integrity)
        verify_freeze(folder)
        results[source] = integrity
    return results


# Independent QA handoff identities for the immutable original run, not sourced from
# the mutable integrity.json next to the predictions. New runs need their own QA handoff.
_ORIGINAL_FREEZE = {
    'bgl_2k': '32fabe0da57f4ab61f2c01b7b8bd949ed75d6a6d8d447d672cad0773833a140f',
    'nab_speed_7578': '711d75b8a87c960464bf84ce5a76511f1008696584badb92c45188b82abaef24',
}
_ORIGINAL_PREDICTION = {
    'bgl_2k': '9dc932312d1c4933028b4e652261404dd47692f2f15de20a6fdecf50fb87af05',
    'nab_speed_7578': '7b3da37a6b60175b526eee985b9725c7e024ca1eba74a80b3553e290fd9a7ce8',
}
_ORIGINAL_CODE = '5aa38b505662023354a6fea1f5ef3d3e703e8d014c1af8b76006afe7b9ff032d'


def _strict_json(content):
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate JSON key')
            result[key] = value
        return result
    return json.loads(content, object_pairs_hook=unique_pairs,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError('nonfinite JSON')))


def _exact(value, keys, name):
    if type(value) is not dict or set(value) != set(keys):
        raise ValueError(f'invalid {name} schema')


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def verify_freeze(folder, *, root=None, trusted_freeze_sha256=None, trusted_predictions_sha256=None):
    """Audit self-hashes, trusted source/splits and strict label-free prediction contract.

    An original code identity is accepted ONLY with the separate immutable QA anchor.
    A new code identity must equal this verifier's current pipeline bytes; for an
    independent evaluation the caller must additionally provide out-of-band anchors.
    """
    folder = Path(folder)
    root = Path(root).resolve() if root is not None else Path(__file__).resolve().parents[2]
    freeze_bytes = (folder / 'freeze.json').read_bytes()
    manifest = _strict_json(freeze_bytes)
    integrity = _strict_json((folder / 'integrity.json').read_bytes())
    _exact(manifest, ('source_id data_kind canonical_complete contract_version seed source_sha256 '
                      'registry_sha256 code_sha256 python numpy sklearn model_kind fitted_tree_state_sha256 '
                      'model_serialization feature_names feature_exclusions training_median training_mad '
                      'mad_zero_policy threshold_selection thresholds comparators grouping split_ids '
                      'eligible_holdout_ids_sha256 evaluation_status label_granularity claim').split(), 'freeze')
    source = manifest['source_id']
    if source not in SOURCES:
        raise ValueError('unknown freeze source')
    freeze_hash = _sha(freeze_bytes)
    if freeze_hash != integrity.get('freeze_sha256'):
        raise ValueError('freeze sha256 mismatch')
    if trusted_freeze_sha256 is not None and freeze_hash != trusted_freeze_sha256:
        raise ValueError('independent freeze anchor mismatch')
    current_code = _sha(Path(__file__).read_bytes())
    if manifest['code_sha256'] == _ORIGINAL_CODE:
        if freeze_hash != _ORIGINAL_FREEZE[source]:
            raise ValueError('original freeze independent anchor mismatch')
        if trusted_predictions_sha256 is None:
            trusted_predictions_sha256 = _ORIGINAL_PREDICTION[source]
    elif manifest['code_sha256'] != current_code:
        raise ValueError('untrusted code identity')
    if (manifest['data_kind'] != 'PUBLIC_REAL' or manifest['canonical_complete'] is not False or
        manifest['contract_version'] != CONTRACT or type(manifest['seed']) is not int or
        manifest['seed'] != SEED or manifest['model_kind'] != 'IsolationForest' or
        manifest['model_serialization'] != 'none; no pickle loaded by serving' or
        manifest['mad_zero_policy'] != 'unit_scale' or
        manifest['threshold_selection'] != 'unlabeled validation 95th quantile' or
        manifest['grouping'] != 'whole calendar day, sorted timestamp; 60/20/20 days' or
        manifest['evaluation_status'] != 'QA_ONLY_FINAL_HOLDOUT_NOT_SCORED' or
        manifest['claim'] != 'public benchmark accessible, not blind private and not VNPT performance'):
        raise ValueError('freeze contract mismatch')
    if manifest['registry_sha256'] != _sha((root / 'data_registry/registry.json').read_bytes()):
        raise ValueError('registry identity mismatch')
    records = load_records(source, root)  # pinned source bytes and physical locators
    by_id = {r['record_id']: r for r in records}
    expected_split = split_records(records)
    _exact(manifest['split_ids'], ('train', 'validation', 'holdout'), 'split')
    if any(type(ids) is not list or any(type(i) is not str for i in ids)
           for ids in manifest['split_ids'].values()) or manifest['split_ids'] != expected_split:
        raise ValueError('split coverage/group chronology mismatch')
    if (manifest['eligible_holdout_ids_sha256'] != _sha(_canonical(expected_split['holdout'])) or
        manifest['source_sha256'] != records[0]['provenance']['file_sha256'] or
        manifest['label_granularity'] != _registry(root)[source]['label_granularity']):
        raise ValueError('source/eligible ID identity mismatch')
    kind = records[0]['source_kind']
    if (manifest['feature_names'] != (['message_length', 'token_count'] if kind == 'log' else ['value']) or
        manifest['feature_exclusions'] != ['raw label', 'severity', 'host', 'timestamp', 'source path', 'future rows'] or
        type(manifest['fitted_tree_state_sha256']) is not str or
        len(manifest['fitted_tree_state_sha256']) != 64 or
        any(type(manifest[k]) is not str or not manifest[k] for k in ('python', 'numpy', 'sklearn'))):
        raise ValueError('model/feature identity mismatch')
    for key in ('training_median', 'training_mad'):
        values = manifest[key]
        if type(values) is not list or len(values) != len(manifest['feature_names']) or not all(_number(x) for x in values):
            raise ValueError('invalid training preprocessing')
    train_x = _features([by_id[i] for i in expected_split['train']], kind)
    if (manifest['training_median'] != np.median(train_x, axis=0).tolist() or
        manifest['training_mad'] != np.median(abs(train_x - np.median(train_x, axis=0)), axis=0).tolist()):
        raise ValueError('train-only preprocessing mismatch')
    _exact(manifest['thresholds'], ('baseline', 'iforest'), 'thresholds')
    _exact(manifest['comparators'], ('baseline', 'iforest'), 'comparators')
    if not all(_number(t) for t in manifest['thresholds'].values()) or manifest['comparators'] != {'baseline': '>', 'iforest': '>'}:
        raise ValueError('invalid frozen threshold/comparator')
    for split_name, filename in (('holdout', 'holdout_predictions.json'), ('validation', 'validation_predictions.json')):
        content = (folder / filename).read_bytes()
        if _sha(content) != integrity.get(split_name + '_predictions_sha256'):
            raise ValueError('prediction sha256 mismatch')
        if split_name == 'holdout' and trusted_predictions_sha256 is not None and _sha(content) != trusted_predictions_sha256:
            raise ValueError('independent prediction anchor mismatch')
        predictions = _strict_json(content)
        if type(predictions) is not list or [p.get('unit_id') if type(p) is dict else None for p in predictions] != expected_split[split_name]:
            raise ValueError('duplicate/missing/extra/out-of-order prediction IDs')
        for p in predictions:
            _exact(p, ('unit_id', 'source_id', 'stream', 'event_time', 'provenance', 'components',
                       'flagged', 'canonical_complete', 'contract_version'), 'prediction')
            record = by_id[p['unit_id']]
            _exact(p['provenance'], ('file_sha256', 'locator'), 'provenance')
            if (type(p['source_id']) is not str or p['source_id'] != source or
                type(p['stream']) is not str or p['stream'] != kind or
                type(p['event_time']) is not str or p['event_time'] != record['timestamp'] or
                p['provenance'] != record['provenance'] or type(p['flagged']) is not bool or
                p['canonical_complete'] is not False or p['contract_version'] != CONTRACT):
                raise ValueError('prediction source/time/provenance/contract mismatch')
            _exact(p['components'], ('baseline', 'iforest'), 'components')
            for name in ('baseline', 'iforest'):
                component = p['components'][name]
                _exact(component, ('score', 'threshold', 'comparator', 'flagged'), 'component')
                if (not _number(component['score']) or not _number(component['threshold']) or
                    component['threshold'] != manifest['thresholds'][name] or
                    type(component['comparator']) is not str or component['comparator'] != '>' or
                    type(component['flagged']) is not bool or
                    component['flagged'] != (component['score'] > component['threshold'])):
                    raise ValueError('invalid score/comparator/flag')
            if p['flagged'] != (p['components']['baseline']['flagged'] or p['components']['iforest']['flagged']):
                raise ValueError('aggregate flag mismatch')
    return manifest


def main():
    parser = argparse.ArgumentParser(description='Offline bounded public-real development/freeze; no final labels')
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(train_and_freeze(args.root, args.output), indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
