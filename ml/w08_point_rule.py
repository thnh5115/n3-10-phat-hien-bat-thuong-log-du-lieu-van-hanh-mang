"""Isolated W08 synthetic point-rule producer, never a learned model or SLA."""
import hashlib
import json
import math
import os
from datetime import datetime
from pathlib import Path
import shutil
import uuid

from poc.ingestion.w08_fixture import load_fixture
from poc.ingestion.pipeline import ingest_file

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / 'poc/contracts/w08-point-rule-config.json'
CONTROL_CONFIG = ROOT / 'poc/contracts/w08-point-rule-controls-config.json'
SCHEMA = ROOT / 'poc/contracts/w08-point-rule-schema.json'
RECIPE = 'n310-w08-synthetic-point-rule-v0.1'
CONTRACT = 'n310-w08-point-rule-v1'
NAMES = ('manifest.json', 'status_ledger.json', 'public_projection.json')
# Approval bindings live outside the JSON payload; a source/config change needs review.
APPROVED_CONFIG_SHA = {
    False: 'f9531971a05aab7c50fc53f053aa95bc5a37b046c9c2c8e6293703e1fbe04bdc',
    True: '364bf9bfe1179e583a4d04eba68f56964ebd7596610e49e297ac1f4eb6cd90d1',
}
APPROVED_SCHEMA_SHA = '5ad8a8e84b7a70d421647eb8f15e561367e77d2fbeb58ac1132cde0295c3de1d'


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf-8')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def strict_json(data):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('duplicate JSON key')
            result[key] = value
        return result
    return json.loads(data, object_pairs_hook=pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite JSON')))


def _keys(obj, expected):
    if type(obj) is not dict or set(obj) != set(expected):
        raise ValueError('unknown or missing keys')


def _source(path, expected):
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError('unsafe source path')
    blob = path.read_bytes()
    if digest(blob) != expected:
        raise ValueError('source identity mismatch')
    return blob


def load_config(control=False):
    path = CONTROL_CONFIG if control else CONFIG
    if digest(path.read_bytes()) != APPROVED_CONFIG_SHA[control] or digest(SCHEMA.read_bytes()) != APPROVED_SCHEMA_SHA:
        raise ValueError('approved config/schema digest mismatch')
    config = strict_json(path.read_bytes())
    _keys(config, ('status', 'contract_version', 'recipe_id', 'rule_version', 'data_kind',
                   'fixture_id', 'input_identity', 'normalization', 'rules', 'output', 'fit'))
    if config['status'] != 'APPROVED_LOCAL_DEVELOPMENT_ONLY' or config['contract_version'] != CONTRACT or config['recipe_id'] != RECIPE or config['rule_version'] != 'w08-point-rule-v0.1' or config['data_kind'] != 'SYNTHETIC':
        raise ValueError('foreign recipe')
    if config['fixture_id'] != ('w08-point-positive-controls-v1' if control else 'w08-synthetic-v1'):
        raise ValueError('foreign fixture')
    _keys(config['input_identity'], ('log', 'metric', 'normalized_sha256', 'expected_total'))
    _keys(config['normalization'], ('loader', 'loader_source_sha256', 'normalizer_source_sha256'))
    if config['normalization']['loader'] != 'poc.ingestion.w08_fixture.load_fixture' or config['normalization']['loader_source_sha256'] != '43b8a50f2940e64e4e084f7c0207ee57b42ebceb0820619c814e6313b02c699f' or config['normalization']['normalizer_source_sha256'] != '28cf7874d392077d1b2e997c4906573d6e2a9cb2a5923784f0353b01b3d87f16':
        raise ValueError('normalization identity mismatch')
    _source(ROOT / 'poc/ingestion/w08_fixture.py', config['normalization']['loader_source_sha256'])
    _source(ROOT / 'poc/ingestion/pipeline.py', config['normalization']['normalizer_source_sha256'])
    _keys(config['rules'], ('log', 'metric'))
    if config['rules'] != {'log': {'feature': 'severity', 'allowed': ['INFO', 'WARN', 'ERROR', 'CRITICAL'], 'flagged_if_in': ['ERROR', 'CRITICAL'], 'unknown_reason': 'unknown-severity'}, 'metric': {'metric_name': 'request_rate', 'unit': 'requests_per_second', 'feature': 'value', 'comparator': '>=', 'threshold': 100.0, 'missing_reason': 'missing-value'}}:
        raise ValueError('rule identity mismatch')
    if config['fit'] != {'kind': 'none', 'seed': None, 'model_version': None, 'split': None, 'calibration': None}:
        raise ValueError('fit forbidden')
    output = config['output']
    _keys(output, ('run_root', 'ledger_name', 'public_name', 'manifest_name', 'unit_id_pattern', 'method', 'canonical_complete'))
    if output != {'run_root': 'poc/reports/w08/point_rule/runs/' + ('controls' if control else 'registered'), 'ledger_name': 'status_ledger.json', 'public_name': 'public_projection.json', 'manifest_name': 'manifest.json', 'unit_id_pattern': 'w08-point-v1:{stream}:{record_id}', 'method': 'rule_only', 'canonical_complete': False}:
        raise ValueError('output path mismatch')
    for stream, filename, source in (('log', 'logs.jsonl', 'w08-control-log' if control else 'w08-log'), ('metric', 'metrics.jsonl', 'w08-control-metric' if control else 'w08-metric')):
        identity = config['input_identity'][stream]
        _keys(identity, ('stream', 'source_id', 'path', 'sha256', 'count'))
        if identity['stream'] != stream or identity['source_id'] != source or identity['path'] != 'poc/fixtures/' + ('w08_point_controls' if control else 'w08') + '/' + filename or type(identity['count']) is not int or identity['count'] < 1:
            raise ValueError('source config mismatch')
        _source(ROOT / identity['path'], identity['sha256'])
    if config['input_identity']['expected_total'] != sum(config['input_identity'][s]['count'] for s in ('log', 'metric')):
        raise ValueError('source count config mismatch')
    if not control and (config['input_identity']['expected_total'] != 53 or config['input_identity']['normalized_sha256'] != '1ce63e8aa421a027f2f1b75e547024ec5fce5557984305e2a8220df07b6755c3'):
        raise ValueError('registered identity mismatch')
    return config


def control_rows():
    result = {}
    for stream in ('log', 'metric'):
        path = ROOT / 'poc/fixtures/w08_point_controls' / (stream + 's.jsonl')
        source_id = 'w08-control-' + stream
        batch = ingest_file(path, stream=stream, source_id=source_id, source_kind='SYNTHETIC', max_bytes=100_000, max_rows=100)
        if batch.counts['quarantined'] or batch.counts['accepted'] != batch.counts['input']:
            raise ValueError('control normalization rejected')
        raw = [strict_json(line) for line in path.read_bytes().splitlines()]
        result[stream] = []
        for original, n in zip(raw, batch.records):
            row = {key: n[key] for key in ('record_id', 'source_id', 'event_time', 'quality_flags')}
            row['source_time'] = original['timestamp'] if n['event_time'] is None else None
            if stream == 'log':
                row.update(severity=n['severity'], message_redacted=n['message_redacted'])
            else:
                row.update(metric_name=n['metric_name'], entity=n['service'], value=n['value'], unit=n['unit'])
            row['evidence_ref'] = 'w08-' + n['record_id']
            result[stream].append(row)
    return result


def validate_rows(rows, config_path=CONFIG, expected_digest='pinned'):
    config = load_config(config_path == CONTROL_CONFIG)
    if set(rows) not in ({'log', 'metric'}, {'log', 'metric', 'manifest'}):
        raise ValueError('input envelope mismatch')
    identity = config['input_identity']
    if any(type(rows[s]) is not list or len(rows[s]) != identity[s]['count'] for s in ('log', 'metric')):
        raise ValueError('row count mismatch')
    normalized = digest(canonical({s: rows[s] for s in ('log', 'metric')}))
    if expected_digest is not None and normalized != identity['normalized_sha256']:
        raise ValueError('normalized identity mismatch')
    seen_ids, seen_refs, seen_units = set(), set(), set()
    for stream in ('log', 'metric'):
        for row in rows[stream]:
            _keys(row, ('record_id', 'source_id', 'event_time', 'source_time', 'quality_flags', 'severity', 'message_redacted', 'evidence_ref') if stream == 'log' else ('record_id', 'source_id', 'event_time', 'source_time', 'quality_flags', 'metric_name', 'entity', 'value', 'unit', 'evidence_ref'))
            rid, ref = row['record_id'], row['evidence_ref']
            if type(rid) is not str or len(rid) != 64 or any(c not in '0123456789abcdef' for c in rid) or row['source_id'] != identity[stream]['source_id'] or ref != 'w08-' + rid:
                raise ValueError('record identity mismatch')
            uid = f'w08-point-v1:{stream}:{rid}'
            if rid in seen_ids or ref in seen_refs or uid in seen_units:
                raise ValueError('duplicate identity')
            seen_ids.add(rid); seen_refs.add(ref); seen_units.add(uid)
            t, source_t = row['event_time'], row['source_time']
            if (t is None) == (source_t is None) or any(type(v) is not str for v in row['quality_flags']) or type(row['quality_flags']) is not list:
                raise ValueError('time/quality shape mismatch')
            try:
                parsed = datetime.fromisoformat(t if t is not None else source_t)
            except (TypeError, ValueError) as exc:
                raise ValueError('timestamp invalid') from exc
            aware = parsed.tzinfo is not None and parsed.utcoffset() is not None
            if aware != (t is not None) or ('timestamp-without-timezone' in row['quality_flags']) != (t is None):
                raise ValueError('timezone inconsistency')
            if stream == 'log':
                if row['severity'] is not None and type(row['severity']) is not str:
                    raise ValueError('severity type')
                if type(row['message_redacted']) is not str:
                    raise ValueError('message type')
            else:
                if row['metric_name'] != 'request_rate' or row['unit'] != 'requests_per_second' or type(row['entity']) not in (str, type(None)):
                    raise ValueError('wrong metric or unit')
                value = row['value']
                if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
                    raise ValueError('nonfinite or invalid measurement')
    return normalized


def score(rows, config, run_id):
    ledger, public = [], []
    counts = {s: {'input': len(rows[s]), 'scored': 0, 'not_scoreable': 0, 'flagged': 0} for s in ('log', 'metric')}
    for stream in ('log', 'metric'):
        for row in rows[stream]:
            observed = row['severity'] if stream == 'log' else row['value']
            reason = ('unknown-severity' if observed not in ('INFO', 'WARN', 'ERROR', 'CRITICAL') else None) if stream == 'log' else ('missing-value' if observed is None else None)
            flag = None if reason else (observed in ('ERROR', 'CRITICAL') if stream == 'log' else observed >= 100.0)
            component = None if reason else {'method': 'rule_only', 'feature': 'severity' if stream == 'log' else 'value', 'comparator': 'in' if stream == 'log' else '>=', 'threshold': ['ERROR', 'CRITICAL'] if stream == 'log' else 100.0, 'observed': observed, 'flagged': flag}
            item = {'stream': stream, 'source_id': row['source_id'], 'record_id': row['record_id'], 'unit_id': f"w08-point-v1:{stream}:{row['record_id']}", 'evidence_ref': row['evidence_ref'], 'event_time': row['event_time'], 'source_time': row['source_time'], 'timezone_status': 'unknown' if row['event_time'] is None else 'explicit', 'quality_flags': row['quality_flags'], 'status': 'not_scoreable' if reason else 'scored', 'reason': reason, 'flagged': flag, 'rule_component': component}
            ledger.append(item)
            counts[stream][item['status']] += 1
            if flag:
                counts[stream]['flagged'] += 1
                public.append({k: item[k] for k in ('unit_id', 'stream', 'source_id', 'record_id', 'event_time', 'source_time', 'timezone_status', 'quality_flags')} | {'unit_kind': 'message' if stream == 'log' else 'metric_point', 'method': 'rule_only', 'evidence_refs': [item['evidence_ref']], 'rule_component': {k: component[k] for k in ('method', 'feature', 'comparator', 'threshold', 'flagged')}})
    counts['total'] = {key: sum(counts[s][key] for s in ('log', 'metric')) for key in ('input', 'scored', 'not_scoreable', 'flagged')}
    return ledger, public, counts


def produce(control=False):
    config_path = CONTROL_CONFIG if control else CONFIG
    config = load_config(control)
    rows = control_rows() if control else load_fixture()
    normalized = validate_rows(rows, config_path)
    config_sha = digest(config_path.read_bytes())
    run_id = digest(canonical({'config_sha256': config_sha, 'normalized_sha256': normalized, 'recipe_id': RECIPE, 'contract_version': CONTRACT}))
    ledger_rows, items, counts = score(rows, config, run_id)
    shared = {'contract_version': CONTRACT, 'recipe_id': RECIPE, 'run_id': run_id, 'data_kind': 'SYNTHETIC'}
    ledger = {**shared, 'rows': ledger_rows}
    public = {**shared, 'rule_version': config['rule_version'], 'config_sha256': config_sha, 'normalized_sha256': normalized, 'canonical_complete': False, 'items': items}
    ledger_bytes, public_bytes = canonical(ledger) + b'\n', canonical(public) + b'\n'
    manifest = {**shared, 'rule_version': config['rule_version'], 'config_sha256': config_sha, 'normalizer_source_sha256': config['normalization']['normalizer_source_sha256'], 'loader_source_sha256': config['normalization']['loader_source_sha256'], 'scorer_source_sha256': digest(Path(__file__).read_bytes()), 'adapter_source_sha256': None, 'input_identity': config['input_identity'], 'counts': counts, 'ledger_sha256': digest(ledger_bytes), 'public_sha256': digest(public_bytes)}
    payloads = {'manifest.json': canonical(manifest) + b'\n', 'status_ledger.json': ledger_bytes, 'public_projection.json': public_bytes}
    parent = ROOT / config['output']['run_root']
    # No consumer-controlled output destination, including symlinked parent components.
    current = ROOT
    for segment in Path(config['output']['run_root']).parts:
        current = current / segment
        if current.is_symlink():
            raise ValueError('unsafe run root')
    target = parent / run_id
    if target.is_symlink():
        raise ValueError('unsafe run directory')
    if target.exists():
        if not target.is_dir() or {p.name for p in target.iterdir()} != set(NAMES) or any((target / name).is_symlink() or (target / name).read_bytes() != blob for name, blob in payloads.items()):
            raise ValueError('published run collision')
        # Exact byte match includes manifest digests and every semantic field rebuilt from pinned input.
        return target
    parent.mkdir(parents=True, exist_ok=True)
    staging = parent / ('.staging-' + uuid.uuid4().hex)
    staging.mkdir(mode=0o700)
    try:
        for name, blob in payloads.items():
            with (staging / name).open('xb') as handle:
                handle.write(blob)
                handle.flush(); os.fsync(handle.fileno())
        try:
            staging.rename(target)  # same-parent, no overwrite; collision checked on repeat
        except FileExistsError as exc:
            raise ValueError('concurrent published run collision') from exc
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return target


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--positive-controls', action='store_true')
    args = parser.parse_args()
    print(produce(control=args.positive_controls))
