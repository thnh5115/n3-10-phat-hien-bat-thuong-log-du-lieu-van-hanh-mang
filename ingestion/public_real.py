"""Offline allowlisted public-source conversion; never stage benchmark labels."""
import argparse
import csv
import hashlib
import io
import json
from datetime import datetime, timezone
from pathlib import Path

from poc.ingestion.pipeline import IngestResult, _normalize

SOURCES = {'bgl_2k', 'nab_speed_7578'}


def convert_registry_source(source_id: str, root: Path) -> IngestResult:
    root = Path(root).resolve()
    if source_id not in SOURCES:
        raise ValueError('unsupported registry source')
    registry = json.loads((root / 'data_registry' / 'registry.json').read_text(encoding='utf8'))
    entry = registry['sources'][source_id]
    path = (root / entry['file']).resolve()
    if (entry['data_kind'] != 'PUBLIC_REAL' or not path.is_relative_to(root / 'datasets')
            or not path.is_file() or path.stat().st_size > 8_000_000):
        raise ValueError('invalid dataset identity')
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != entry['sha256']:
        raise ValueError('dataset digest mismatch')
    records = []
    if source_id == 'bgl_2k':
        for n, line in enumerate(data.decode('utf8').splitlines(), 1):
            fields = line.split(' ', 9)
            if len(fields) != 10 or not fields[1].isdigit():
                raise ValueError('invalid BGL format')
            # The first field is a benchmark alert, deliberately discarded.
            row = {'timestamp': datetime.fromtimestamp(int(fields[1]), timezone.utc).isoformat(),
                   'host': fields[3], 'service': fields[7], 'severity': fields[8], 'message': fields[9]}
            records.append(_normalize(row, 'log', source_id, 'PUBLIC_REAL', digest, f'line:{n}'))
    else:
        reader = csv.DictReader(io.StringIO(data.decode('utf8')), strict=True)
        if reader.fieldnames != ['timestamp', 'value']:
            raise ValueError('invalid NAB columns')
        for n, row in enumerate(reader, 2):
            if set(row) != {'timestamp', 'value'}:
                raise ValueError('invalid NAB row')
            timestamp = datetime.strptime(row['timestamp'], '%Y-%m-%d %H:%M:%S').isoformat()
            normalized = {'timestamp': timestamp, 'metric_name': 'speed_7578',
                          'service': 'MnDOT_traffic_sensor', 'value': row['value']}
            records.append(_normalize(normalized, 'metric', source_id, 'PUBLIC_REAL', digest,
                                      f'line:{n}', public_unknown_unit=True))
    if len(records) != entry['rows'] or len({r['record_id'] for r in records}) != len(records):
        raise ValueError('dataset row count mismatch')
    return IngestResult(records, [], {'input': len(records), 'accepted': len(records),
                                      'quarantined': 0, 'skipped': 0, 'duplicates': 0})


def main(argv=None):
    parser = argparse.ArgumentParser(description='Local research data -> normalized JSONL; no labels')
    parser.add_argument('--dataset-registry-id', required=True, choices=sorted(SOURCES))
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--quarantine', type=Path, required=True)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    forbidden = [root / sub for sub in ('ml/public', 'public', 'backend', 'frontend', 'reports', 'dist', 'contracts', 'datasets')]
    for target in (args.output, args.quarantine):
        if (not target.is_absolute() or target.is_symlink() or target.suffix != '.jsonl'
                or not target.parent.is_dir() or any(target.resolve().is_relative_to(p) for p in forbidden)):
            parser.error('outputs must be separate absolute private local JSONL files')
    if args.output.resolve() == args.quarantine.resolve():
        parser.error('output paths must differ')
    try:
        result = convert_registry_source(args.dataset_registry_id, root)
    except (ValueError, OSError, KeyError, UnicodeError):
        parser.error('registry source failed integrity/format checks')
    args.output.write_text(''.join(json.dumps(r, allow_nan=False) + '\n' for r in result.records), encoding='utf8')
    args.quarantine.write_text('', encoding='utf8')
    print(json.dumps(result.counts))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
