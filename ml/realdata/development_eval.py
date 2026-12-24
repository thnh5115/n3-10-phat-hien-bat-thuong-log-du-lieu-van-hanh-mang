"""Explicit public BGL validation evaluation; NEVER opens holdout labels."""
import argparse
import hashlib
import json
from pathlib import Path

from sklearn.metrics import average_precision_score
from .pipeline import verify_freeze


def evaluate_bgl_validation(root, folder):
    root, folder = Path(root).resolve(), Path(folder).resolve()
    freeze = verify_freeze(folder)
    if freeze['source_id'] != 'bgl_2k':
        raise ValueError('only BGL message-alert validation supported')
    raw = (root / 'datasets/bgl/BGL_2k.log').read_bytes()
    if hashlib.sha256(raw).hexdigest() != freeze['source_sha256']:
        raise ValueError('source sha256 changed')
    # Read ONLY selected validation line IDs; no holdout label materialization.
    ids = freeze['split_ids']['validation']
    indices = {int(uid.split(':')[1]): uid for uid in ids}
    truth = {}
    for lineno, line in enumerate(raw.decode('utf-8').splitlines(), 1):
        if lineno in indices:
            truth[indices[lineno]] = int(line.split(' ', 1)[0] != '-')
    if len(truth) != len(ids):
        raise ValueError('validation label coverage mismatch')
    preds = json.loads((folder / 'validation_predictions.json').read_text())
    y = [truth[i] for i in ids]
    results = {}
    for name in ('baseline', 'iforest'):
        components = [p['components'][name] for p in preds]
        scores = [c['score'] for c in components]
        flags = [c['flagged'] for c in components]
        tp = sum(a == 1 and b for a, b in zip(y, flags))
        fp = sum(a == 0 and b for a, b in zip(y, flags))
        tn = sum(a == 0 and not b for a, b in zip(y, flags))
        fn = sum(a == 1 and not b for a, b in zip(y, flags))
        div = lambda n, d: n / d if d else None
        results[name] = {'tp': tp, 'fp': fp, 'tn': tn, 'fn': fn,
                         'precision': div(tp, tp + fp), 'recall': div(tp, tp + fn),
                         'f1': div(2 * tp, 2 * tp + fp + fn), 'fpr': div(fp, fp + tn),
                         'average_precision': float(average_precision_score(y, scores)) if any(y) else None,
                         'pr_auc_definition': 'sklearn average_precision_score (AP); not trapezoidal area'}
    return {'source_id': 'bgl_2k', 'evaluation_kind': 'PUBLIC_BGL_VALIDATION_ONLY',
            'label_granularity': 'message_alert_not_incident', 'support': len(ids),
            'freeze_sha256': hashlib.sha256((folder / 'freeze.json').read_bytes()).hexdigest(),
            'results': results, 'limitation': 'public benchmark alert labels; no independent blind/VNPT claim'}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--folder', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError('do not overwrite development evidence')
    result = evaluate_bgl_validation(args.root, args.folder)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    print(json.dumps(result, allow_nan=False))


if __name__ == '__main__':
    main()
