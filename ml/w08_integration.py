"""W08 same-input detector gate: no scoring until feature/unit/state contract exists.

This is not an export wrapper around serving.export_public: that tutorial fits
independent generated windows. Do not emit predictions from incompatible input.
"""
import hashlib
import json
from pathlib import Path

from poc.ingestion.w08_fixture import load_fixture

ROOT = Path(__file__).resolve().parents[1]


def _canonical(rows):
    return json.dumps({s: rows[s] for s in ('log', 'metric')}, sort_keys=True,
                      separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')


def inspect_compatibility(normalized=None):
    """Identify actual registered input and report why existing recipe rejects it.

    Caller-supplied normalized records must byte-match the freshly normalized
    fixture in canonical form. A changed input cannot inherit registered lineage.
    """
    registered = load_fixture()
    if normalized is not None and _canonical(normalized) != _canonical(registered):
        raise ValueError('normalized fixture mismatch')
    rows = registered
    return {
        'status': 'BLOCKED_INCOMPATIBLE_RECIPE', 'data_kind': 'SYNTHETIC',
        'normalized_count': {s: len(rows[s]) for s in ('log', 'metric')},
        'normalized_record_sha256': hashlib.sha256(_canonical(rows)).hexdigest(),
        'source_files': {s: {'path': f'poc/fixtures/w08/{name}',
                             'sha256': rows['manifest'][s]['input_sha256']}
                         for s, name in (('log', 'logs.jsonl'), ('metric', 'metrics.jsonl'))},
        'recipe': {'serving_sha256': hashlib.sha256((ROOT / 'ml/serving.py').read_bytes()).hexdigest(),
                   'pipeline_sha256': hashlib.sha256((ROOT / 'ml/pipeline.py').read_bytes()).hexdigest(),
                   'serving_feature': 'log: [window count, count/10]; metric: [window mean, window std]',
                   'serving_split': '48 generated train windows, 18 validation windows, 12 test windows per stream; seed 7',
                   'serving_comparators': 'IF score > validation p95; rule observed >= 5 log or >= 70 metric'},
        'incompatibilities': {
            'log': {'feature': 'log window count plus count/10 vs redacted message record',
                    'unit': 'message records cannot become counts without an approved grouping/count rule'},
            'metric': {'unit': 'tutorial window mean/std and >=70 vs request_rate points in requests_per_second',
                       'missing': 'one null measurement cannot be scored as finite input'},
            'shared': {'state': 'tutorial model fits independent generated 78 windows per stream; no fixture-trained frozen model'}},
    }


def require_compatible():
    """Fail before artifact writing; no rule-only score or invented mapping."""
    result = inspect_compatibility()
    raise ValueError(result['status'] + ': no compatible model, features and unit mapping')


def main():
    print(json.dumps(inspect_compatibility(), sort_keys=True, allow_nan=False))
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
