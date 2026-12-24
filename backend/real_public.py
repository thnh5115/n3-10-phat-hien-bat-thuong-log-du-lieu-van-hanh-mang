"""Offline allowlisted projection of pinned label-free ML predictions to public serving JSON."""
import argparse
import hashlib
import json
import math
from pathlib import Path

FREEZE = {'bgl_2k': ('32fabe0da57f4ab61f2c01b7b8bd949ed75d6a6d8d447d672cad0773833a140f',
                     '9dc932312d1c4933028b4e652261404dd47692f2f15de20a6fdecf50fb87af05'),
          'nab_speed_7578': ('711d75b8a87c960464bf84ce5a76511f1008696584badb92c45188b82abaef24',
                             '7b3da37a6b60175b526eee985b9725c7e024ca1eba74a80b3553e290fd9a7ce8')}
VERSION = 'mr-ta-dm-candidate-0.2.0'


def _read_pinned(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('prediction/freeze integrity mismatch')
    return json.loads(data, parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite')))


def validate_prediction(doc, source_id, source_sha):
    if type(doc) is not dict or set(doc) != {'unit_id', 'source_id', 'stream', 'event_time', 'provenance', 'components', 'flagged', 'canonical_complete', 'contract_version'}:
        raise ValueError('invalid prediction fields')
    kind = 'log' if source_id == 'bgl_2k' else 'metric'
    provenance = doc['provenance']
    if (doc['source_id'] != source_id or doc['stream'] != kind or doc['contract_version'] != VERSION
            or doc['canonical_complete'] is not False or type(doc['flagged']) is not bool
            or type(doc['unit_id']) is not str or not doc['unit_id'].startswith(source_id + ':')
            or type(doc['event_time']) is not str or type(provenance) is not dict
            or set(provenance) != {'file_sha256', 'locator'} or provenance['file_sha256'] != source_sha
            or type(provenance['locator']) is not str or not provenance['locator'].startswith('line:')):
        raise ValueError('invalid prediction identity')
    components = doc['components']
    if type(components) is not dict or set(components) != {'baseline', 'iforest'}:
        raise ValueError('invalid components')
    for component in components.values():
        if (type(component) is not dict or set(component) != {'score', 'threshold', 'comparator', 'flagged'}
                or type(component['score']) not in (float, int) or type(component['threshold']) not in (float, int)
                or not math.isfinite(component['score']) or not math.isfinite(component['threshold'])
                or component['comparator'] != '>' or type(component['flagged']) is not bool
                or component['flagged'] != (component['score'] > component['threshold'])):
            raise ValueError('invalid component decision')
    if doc['flagged'] != any(c['flagged'] for c in components.values()):
        raise ValueError('invalid aggregate decision')
    return doc


def project_predictions(root: Path, output: Path):
    root, output = Path(root).resolve(), Path(output)
    allowed = root / 'public' / 'phase2' / 'anomalies.json'
    # Temporary direct child output permits isolated tests; CLI uses the canonical path.
    if output.suffix != '.json' or output.is_symlink() or not output.is_absolute():
        raise ValueError('invalid output')
    items, total = [], 0
    for source_id, (freeze_sha, prediction_sha) in FREEZE.items():
        folder = root / 'reports' / 'phase2' / 'ml_run_001' / source_id
        freeze = _read_pinned(folder / 'freeze.json', freeze_sha)
        predictions = _read_pinned(folder / 'holdout_predictions.json', prediction_sha)
        if (freeze['source_id'] != source_id or freeze['contract_version'] != VERSION
                or freeze['data_kind'] != 'PUBLIC_REAL' or type(predictions) is not list
                or len(predictions) != len(freeze['split_ids']['holdout'])):
            raise ValueError('invalid pinned prediction collection')
        if [p['unit_id'] for p in predictions] != freeze['split_ids']['holdout']:
            raise ValueError('holdout IDs mismatch')
        for doc in predictions:
            validate_prediction(doc, source_id, freeze['source_sha256'])
            total += 1
            if not doc['flagged']:
                continue
            # Explicit projection: no source message, private truth, labels, or evaluator.
            items.append({'unit_id': doc['unit_id'].replace(':', '_'), 'source_id': source_id,
                          'stream': doc['stream'], 'data_kind': 'PUBLIC_REAL',
                          'unit_kind': 'message' if doc['stream'] == 'log' else 'metric_point',
                          'method': 'baseline_iforest_or', 'contract_version': VERSION,
                          'canonical_complete': False, 'flagged': True,
                          'event_time': doc['event_time'] if doc['stream'] == 'log' else None,
                          'source_time': doc['event_time'],
                          'components': doc['components'],
                          'model_version': freeze_sha,
                          'evidence_refs': [doc['unit_id']],
                          'provenance': {'source': source_id, 'locator': doc['provenance']['locator'],
                                         'file_sha256': doc['provenance']['file_sha256'],
                                         'quality_flags': [] if doc['stream'] == 'log' else ['timestamp-without-timezone', 'unit-unknown']}})
    if len({item['unit_id'] for item in items}) != len(items):
        raise ValueError('duplicate projection IDs')
    output.write_text(json.dumps({'data_kind': 'PUBLIC_REAL', 'contract_version': VERSION, 'items': items},
                                 allow_nan=False, separators=(',', ':')) + '\n', encoding='utf8')
    return {'input': total, 'flagged': len(items)}


def main(argv=None):
    parser = argparse.ArgumentParser(description='Pinned holdout predictions -> sanitized public-real artifact')
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.resolve() != (args.root.resolve() / 'public' / 'phase2' / 'anomalies.json'):
        parser.error('output must be poc/public/phase2/anomalies.json')
    try:
        print(json.dumps(project_predictions(args.root, args.output)))
    except (OSError, ValueError, TypeError, KeyError):
        parser.error('pinned prediction projection failed integrity/contract validation')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
