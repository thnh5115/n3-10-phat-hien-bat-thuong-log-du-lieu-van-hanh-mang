"""Registered, bounded W08 synthetic input only; no benchmark data or serving paths."""
import hashlib
import json
from pathlib import Path
from poc.ingestion.pipeline import ingest_file

ROOT = Path(__file__).resolve().parents[1] / 'fixtures' / 'w08'
REGISTERED = {'log': ('logs.jsonl', 'w08-log'), 'metric': ('metrics.jsonl', 'w08-metric')}


def load_fixture():
    result = {'manifest': {}}
    for stream, (name, source_id) in REGISTERED.items():
        path = ROOT / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 100_000:
            raise ValueError('fixture unavailable')
        batch = ingest_file(path, stream=stream, source_id=source_id,
                            source_kind='SYNTHETIC', max_bytes=100_000, max_rows=100)
        if batch.counts['quarantined'] or batch.counts['accepted'] < 25:
            raise ValueError('fixture rejected')
        # Input is a fixed registered fixture. Preserve naive source timestamps without
        # inventing a timezone; never expose the source row or file locator.
        rows = [json.loads(line) for line in path.read_text(encoding='utf8').splitlines()]
        if len(rows) != len(batch.records):
            raise ValueError('fixture row mismatch')
        result[stream] = []
        for raw, normalized in zip(rows, batch.records):
            ref = 'w08-' + normalized['record_id']
            item = {key: normalized[key] for key in ('record_id', 'source_id', 'event_time', 'quality_flags')}
            item['source_time'] = raw['timestamp'] if normalized['event_time'] is None else None
            if stream == 'log':
                item.update(severity=normalized['severity'], message_redacted=normalized['message_redacted'])
            else:
                item.update(metric_name=normalized['metric_name'], entity=normalized['service'],
                            value=normalized['value'], unit=normalized['unit'])
            item['evidence_ref'] = ref
            result[stream].append(item)
        result['manifest'][stream] = {**batch.counts, 'source_id': source_id,
                                      'input_sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    return result


def write_batch(fixture_id: str, output: Path):
    """Operator-only, deterministic isolated export; no arbitrary source input."""
    if fixture_id != 'w08-synthetic-v1':
        raise ValueError('unregistered fixture')
    output = Path(output)
    if not output.is_absolute() or output.is_symlink() or not output.is_dir() or output.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError('isolated existing output directory required')
    batch = load_fixture()
    manifest = {'run_id': hashlib.sha256(json.dumps(batch['manifest'], sort_keys=True).encode()).hexdigest(),
                'data_mode': 'SYNTHETIC', **batch['manifest']}
    payloads = {'logs.jsonl': ''.join(json.dumps(r, allow_nan=False) + '\n' for r in batch['log']),
                'metrics.jsonl': ''.join(json.dumps(r, allow_nan=False) + '\n' for r in batch['metric']),
                'manifest.json': json.dumps(manifest, sort_keys=True) + '\n'}
    if any((output / name).is_symlink() or ((output / name).exists() and
           (output / name).read_text(encoding='utf8') != text) for name, text in payloads.items()):
        raise ValueError('output collision')
    for name, text in payloads.items():
        target = output / name
        if not target.exists():
            with target.open('x', encoding='utf8') as handle:
                handle.write(text)
    return manifest


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description='W08 registered synthetic fixture batch (CLI only)')
    parser.add_argument('--fixture-id', required=True, choices=['w08-synthetic-v1'])
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        manifest = write_batch(args.fixture_id, args.output)
    except (ValueError, OSError):
        parser.error('registered fixture batch rejected')
    print(json.dumps(manifest, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
