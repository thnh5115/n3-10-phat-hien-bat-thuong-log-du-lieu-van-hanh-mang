"""Independent QA-only evaluator. Never import from API/serving; no label examples.

Custodian supplies a private, complete message-level ID->0/1 mapping for BGL.
NAB window-level annotations require an approved window matching protocol first.
"""
import argparse
import json
import math
from pathlib import Path

from sklearn.metrics import average_precision_score
from .pipeline import verify_freeze


def evaluate_private(folder, labels_path, release_path, *, custodian_root,
                     trusted_freeze_sha256=None, trusted_predictions_sha256=None):
    folder = Path(folder).resolve()
    labels_path, release_path = Path(labels_path).resolve(), Path(release_path).resolve()
    custodian_root = Path(custodian_root).resolve()
    if not labels_path.is_relative_to(custodian_root) or not labels_path.is_file():
        raise ValueError('labels must be in custodian-controlled path')
    if labels_path.is_relative_to(Path(__file__).resolve().parents[2]) or custodian_root.is_relative_to(Path(__file__).resolve().parents[2]):
        raise ValueError('custodian labels must live outside public serving/project poc tree')
    project = Path(__file__).resolve().parents[3]
    qa_reports = project / 'poc/reports/phase2/qa_holdout'
    qa_scratch = project / '.phase2-evaluation-private'
    if (release_path.is_relative_to(custodian_root) or release_path.is_relative_to(folder) or
        release_path == labels_path or not
        (release_path.is_relative_to(qa_reports) or release_path.is_relative_to(qa_scratch))):
        raise ValueError('release must be outside private/prediction/public/serving roots; QA report allowlist only')
    if release_path.exists():
        raise ValueError('release exists; do not overwrite QA evidence')
    freeze = verify_freeze(folder, trusted_freeze_sha256=trusted_freeze_sha256,
                           trusted_predictions_sha256=trusted_predictions_sha256)  # before label read
    # Current-code runs need a separately handed-off QA anchor, never their mutable
    # sibling integrity.json; legacy run001 is bound to the published QA anchors.
    from .pipeline import _ORIGINAL_CODE
    if freeze['code_sha256'] != _ORIGINAL_CODE and (not trusted_freeze_sha256 or not trusted_predictions_sha256):
        raise ValueError('release requires independent QA freeze and prediction anchors')
    if freeze['source_id'] != 'bgl_2k':
        raise ValueError('NAB anomaly-window matching protocol not approved; no point-label conversion')
    payload = json.loads(labels_path.read_text(encoding='utf-8'))
    ids = freeze['split_ids']['holdout']
    if set(payload) != {'label_granularity', 'labels'} or payload['label_granularity'] != 'message_alert':
        raise ValueError('incompatible label granularity')
    truth = payload['labels']
    if not isinstance(truth, dict) or set(truth) != set(ids) or any(type(v) is not int or v not in (0, 1) for v in truth.values()):
        raise ValueError('label coverage/type mismatch')
    predictions = json.loads((folder / 'holdout_predictions.json').read_text(encoding='utf-8'))
    y = [truth[i] for i in ids]
    results = {}
    for name in ('baseline', 'iforest'):
        score = [p['components'][name]['score'] for p in predictions]
        flags = [p['components'][name]['flagged'] for p in predictions]
        tp = sum(a == 1 and b for a, b in zip(y, flags))
        fp = sum(a == 0 and b for a, b in zip(y, flags))
        tn = sum(a == 0 and not b for a, b in zip(y, flags))
        fn = sum(a == 1 and not b for a, b in zip(y, flags))
        div = lambda num, den: num / den if den else None
        results[name] = {'tp': tp, 'fp': fp, 'tn': tn, 'fn': fn,
                         'precision': div(tp, tp + fp), 'recall': div(tp, tp + fn),
                         'f1': div(2 * tp, 2 * tp + fp + fn), 'fpr': div(fp, fp + tn),
                         'average_precision': float(average_precision_score(y, score)) if any(y) else None,
                         'pr_auc_definition': 'sklearn average_precision_score (AP), not trapezoidal PR-AUC'}
    release = {'source_id': freeze['source_id'], 'evaluation_kind': 'QA_PUBLIC_DATASET_HOLDOUT_NOT_PRIVATE_BLIND',
               'freeze_sha256': json.loads((folder / 'integrity.json').read_text())['freeze_sha256'],
               'label_granularity': 'message_alert', 'support': len(ids), 'results': results,
               'limitation': 'public BGL labels are already accessible; not VNPT or private blind evaluation'}
    if release_path.exists():
        raise ValueError('release exists; do not overwrite QA evidence')
    release_path.parent.mkdir(parents=True, exist_ok=True)
    release_path.write_text(json.dumps(release, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    return release


def main():
    parser = argparse.ArgumentParser(description='QA-only evaluator; BGL message-alert labels; never serving')
    parser.add_argument('--folder', type=Path, required=True)
    parser.add_argument('--labels', type=Path, required=True)
    parser.add_argument('--custodian-root', type=Path, required=True)
    parser.add_argument('--release', type=Path, required=True)
    parser.add_argument('--trusted-freeze-sha256', help='independent QA handoff, not integrity.json')
    parser.add_argument('--trusted-predictions-sha256', help='independent QA holdout prediction handoff')
    args = parser.parse_args()
    result = evaluate_private(args.folder, args.labels, args.release, custodian_root=args.custodian_root,
                              trusted_freeze_sha256=args.trusted_freeze_sha256,
                              trusted_predictions_sha256=args.trusted_predictions_sha256)
    print(json.dumps({'release': str(args.release), 'support': result['support']}))


if __name__ == '__main__':
    main()
