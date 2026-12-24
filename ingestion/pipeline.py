"""Offline bounded JSONL/CSV log and metric canonicalization.

VNPT_AUTHORIZED is a *local file contract*, not an enterprise connector.
No raw source rows are written to quarantine or diagnostics.
"""
import argparse
import csv
import hashlib
import io
import json
import math
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

KINDS = frozenset({'PUBLIC_REAL', 'PUBLIC_SYNTHETIC', 'VNPT_AUTHORIZED', 'SYNTHETIC'})
FIELDS = frozenset({'timestamp', 'message', 'host', 'service', 'severity', 'metric_name', 'value', 'unit', 'source_locator'})
IDENT = re.compile(r'^[A-Za-z0-9_.:-]{1,128}$')
SECRET = re.compile(r'(?i)\b(password|passwd|token|api[_-]?key|secret|user|email)\s*[:=]\s*[^\s,;]+')
EMAIL = re.compile(r'(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b')
MAX_BYTES = 8_000_000
MAX_ROWS = 50_000


@dataclass
class IngestResult:
    records: list[dict]
    quarantine: list[dict]
    counts: dict[str, int]


def _pairs(pairs):
    result = {}
    for key, val in pairs:
        if key in result:
            raise ValueError('duplicate-key')
        result[key] = val
    return result


def _field(value, *, required=False):
    if value is None or value == '':
        if required:
            raise ValueError('missing-required-field')
        return None
    if not isinstance(value, str) or not IDENT.fullmatch(value):
        raise ValueError('invalid-identifier')
    return value


def _normalize(row, stream, source_id, source_kind, digest, locator, *, public_unknown_unit=False):
    if type(row) is not dict or not set(row) <= FIELDS:
        raise ValueError('unknown-field')
    timestamp = row.get('timestamp')
    if not isinstance(timestamp, str) or not timestamp.strip():
        raise ValueError('missing-timestamp')
    try:
        parsed = datetime.fromisoformat(timestamp)
    except ValueError:
        raise ValueError('invalid-timestamp') from None
    aware = parsed.tzinfo is not None and parsed.utcoffset() is not None
    event_time = parsed.isoformat() if aware else None
    flags = [] if aware else ['timestamp-without-timezone']
    common = {'record_id': hashlib.sha256(f'{source_id}\0{digest}\0{locator}'.encode()).hexdigest(),
              'source_id': source_id, 'source_kind': source_kind, 'source_file_sha256': digest,
              'source_locator': locator, 'event_time': event_time,
              'timezone_status': 'explicit' if aware else 'unknown', 'quality_flags': flags,
              'stream': stream}
    if stream == 'log':
        message = row.get('message')
        if not isinstance(message, str) or not message.strip() or len(message) > 4096:
            raise ValueError('invalid-message')
        common.update({'host': _field(row.get('host')), 'service': _field(row.get('service')),
                       'severity': _field(row.get('severity')),
                       'message_redacted': EMAIL.sub('[REDACTED]', SECRET.sub(lambda m: m.group(1) + '=[REDACTED]', message))})
    else:
        name = _field(row.get('metric_name'), required=True)
        unit = _field(row.get('unit'), required=not public_unknown_unit)
        if public_unknown_unit and unit is None:
            common['quality_flags'].append('unit-unknown')
        value = row.get('value')
        if value is None and source_kind == 'SYNTHETIC':
            numeric = None
            common['quality_flags'].append('missing-value')
        else:
            if isinstance(value, bool):
                raise ValueError('invalid-value')
            try:
                numeric = float(value)
            except (TypeError, ValueError, OverflowError):
                raise ValueError('invalid-value') from None
            if not math.isfinite(numeric):
                raise ValueError('nonfinite-value')
        common.update({'host': _field(row.get('host')), 'service': _field(row.get('service')),
                       'metric_name': name, 'value': numeric, 'unit': unit})
    return common


def ingest_file(path: Path, *, stream: str, source_id: str, source_kind: str,
                authorized_local: bool = False, max_bytes: int = MAX_BYTES, max_rows: int = MAX_ROWS) -> IngestResult:
    path = Path(path)
    if (not path.is_absolute() or path.is_symlink() or not path.is_file()
            or path.suffix.lower() not in ('.csv', '.jsonl')):
        raise ValueError('input must be an existing absolute local CSV/JSONL regular file')
    if stream not in ('log', 'metric') or source_kind not in KINDS:
        raise ValueError('invalid stream or source kind')
    _field(source_id, required=True)
    if source_kind == 'VNPT_AUTHORIZED' and not authorized_local:
        raise ValueError('VNPT local-file authorization required')
    if not 0 < max_bytes <= MAX_BYTES or not 0 < max_rows <= MAX_ROWS or path.stat().st_size > max_bytes:
        raise ValueError('input exceeds limits')
    data = path.read_bytes()
    if len(data) > max_bytes:
        raise ValueError('input exceeds byte limit')
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ValueError('invalid UTF-8') from None
    digest = hashlib.sha256(data).hexdigest()
    records, quarantine = [], []
    counts = dict.fromkeys(('input', 'accepted', 'quarantined', 'skipped', 'duplicates'), 0)
    if path.suffix.lower() == '.jsonl':
        rows = ((f'line:{i}', line) for i, line in enumerate(text.splitlines(), 1))
    else:
        reader = csv.DictReader(io.StringIO(text, newline=''), strict=True)
        if reader.fieldnames is None or len(set(reader.fieldnames)) != len(reader.fieldnames) or not set(reader.fieldnames) <= FIELDS:
            raise ValueError('invalid CSV header')
        rows = ((f'row:{i}', row) for i, row in enumerate(reader, 2))
    seen = set()
    try:
        for physical_locator, raw in rows:
            if counts['input'] >= max_rows:
                raise ValueError('input exceeds row limit')
            counts['input'] += 1
            if raw == '':
                counts['skipped'] += 1
                continue
            try:
                row = (json.loads(raw, object_pairs_hook=_pairs,
                                  parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite-json')))
                       if isinstance(raw, str) else raw)
                if type(row) is not dict:
                    raise ValueError('invalid-row')
                supplied = row.get('source_locator')
                locator = _field(supplied) if supplied is not None else physical_locator
                if locator in seen:
                    counts['duplicates'] += 1
                    continue
                record = _normalize(row, stream, source_id, source_kind, digest, locator)
                seen.add(locator)
                records.append(record)
                counts['accepted'] += 1
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                reason = str(exc) if str(exc) in {'duplicate-key', 'nonfinite-json', 'missing-required-field',
                    'invalid-identifier', 'unknown-field', 'missing-timestamp', 'invalid-timestamp',
                    'invalid-message', 'invalid-value', 'nonfinite-value', 'invalid-row'} else 'invalid-row'
                quarantine.append({'locator': physical_locator, 'reason': reason})
                counts['quarantined'] += 1
    except csv.Error:
        raise ValueError('invalid CSV structure') from None
    assert counts['input'] == sum(counts[k] for k in ('accepted', 'quarantined', 'skipped', 'duplicates'))
    return IngestResult(records, quarantine, counts)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Offline bounded local ingestion (not a serving endpoint)')
    for name in ('input', 'output', 'quarantine', 'stream', 'source-id', 'source-kind'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--authorized-local', action='store_true')
    args = parser.parse_args(argv)
    source, output, quarantine = Path(args.input), Path(args.output), Path(args.quarantine)
    protected = Path(__file__).resolve().parents[1]
    prohibited = [protected / 'ml' / 'public', protected / 'backend' / 'fixtures', protected / 'frontend',
                  protected / 'dist', protected / 'reports', protected / 'contracts']
    if any(target.resolve().is_relative_to(folder.resolve()) for target in (output, quarantine) for folder in prohibited):
        parser.error('outputs cannot be placed in serving/public/report directories')
    if (not output.is_absolute() or not quarantine.is_absolute() or output == quarantine
            or source in (output, quarantine) or output.is_symlink() or quarantine.is_symlink()
            or not output.parent.is_dir() or not quarantine.parent.is_dir()):
        parser.error('outputs must be separate absolute local files in existing directories')
    try:
        result = ingest_file(source, stream=args.stream, source_id=args.source_id,
                             source_kind=args.source_kind, authorized_local=args.authorized_local)
    except (ValueError, OSError):
        parser.error('input rejected; check local path, authorization and bounds')
    # Quarantine is never part of serving/public artifacts; no raw rows or messages.
    output.write_text(''.join(json.dumps(r, ensure_ascii=False, allow_nan=False) + '\n' for r in result.records), encoding='utf8')
    quarantine.write_text(''.join(json.dumps(r) + '\n' for r in result.quarantine), encoding='utf8')
    print(json.dumps(result.counts))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
