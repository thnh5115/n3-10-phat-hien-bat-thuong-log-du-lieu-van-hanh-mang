"""Independent fail-closed consumer of fixed, synthetic W08 producer runs."""
import base64
import hashlib
import json
import math
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from poc.ingestion.pipeline import ingest_file
from poc.ingestion.w08_fixture import load_fixture

ROOT = Path(__file__).resolve().parents[2]
RUN_ROOT = ROOT / 'poc/reports/w08/point_rule/runs'
CONTRACT = 'n310-w08-point-rule-v1'
RECIPE = 'n310-w08-synthetic-point-rule-v0.1'
RUNS = {
    'registered': ('cc65ce6e18b3b5908aec4d061c73b076d8d18e6783adeb11e792948f25ddc9b9', 'aeca58f178bfc1b1f7b3827e63447cae4a69c074a07916a7674b6fef5af83052', 'f9531971a05aab7c50fc53f053aa95bc5a37b046c9c2c8e6293703e1fbe04bdc', '1ce63e8aa421a027f2f1b75e547024ec5fce5557984305e2a8220df07b6755c3', 53),
    'controls': ('7dcc6e4df67611bc1da7c72762922bfa142ef475c7165039b83cbcc1a296b9aa', '26b89c7b094020277db10894792790dd1f2b805bf6291b8f6b6167c760cccf88', '364bf9bfe1179e583a4d04eba68f56964ebd7596610e49e297ac1f4eb6cd90d1', 'b0fbd73fd5940c9ffffdf8774de6abd78deef4dfd64ce2997bf9aeb374114816', 11),
}
SOURCE_HASHES = {'poc/ingestion/pipeline.py': '28cf7874d392077d1b2e997c4906573d6e2a9cb2a5923784f0353b01b3d87f16', 'poc/ingestion/w08_fixture.py': '43b8a50f2940e64e4e084f7c0207ee57b42ebceb0820619c814e6313b02c699f', 'poc/ml/w08_point_rule.py': 'c9ca8f92bcdb5a0bbbf6f3d7451343b4e79afd35d64ba07aa74b2f7802ae7745', 'poc/contracts/w08-point-rule-schema.json': '5ad8a8e84b7a70d421647eb8f15e561367e77d2fbeb58ac1132cde0295c3de1d'}
RAW_HASHES = {'registered': ('0232f068d4637198bc02129d486268d2941881da44b0af88e1bc130f4af1b057', '3991d4c63df6a14d2237456089d91edf7b0ae786935d761fdebeec8372ed3d77'), 'controls': ('bc8381a4807e3334879d131db4bcac7ecd2a55b64b3158c362d97e63f3ddde50', 'ba662e4e2f5072c7a3655aa3a987d6808c9d8add81aeec0d9aef4bcd6c97c9de')}


def _sha(blob):
    return hashlib.sha256(blob).hexdigest()


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()


def _exact(obj, keys):
    if type(obj) is not dict or set(obj) != set(keys):
        raise ValueError('invalid producer shape')


def _read(path, expected=None):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 2_000_000:
        raise ValueError('unavailable producer file')
    blob = path.read_bytes()
    if expected is not None and _sha(blob) != expected:
        raise ValueError('producer identity mismatch')
    return blob


def _json(blob):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError('duplicate producer key')
            obj[key] = value
        return obj
    return json.loads(blob, object_pairs_hook=unique,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite producer number')))


def _sources(dataset, config):
    folder = 'w08' if dataset == 'registered' else 'w08_point_controls'
    result = {'log': [], 'metric': []}
    for stream, expected_hash in zip(('log', 'metric'), RAW_HASHES[dataset]):
        path = ROOT / 'poc/fixtures' / folder / (stream + 's.jsonl')
        raw = _read(path, expected_hash)
        source_id = ('w08-' if dataset == 'registered' else 'w08-control-') + stream
        ident = config['input_identity'][stream]
        _exact(ident, ('stream', 'source_id', 'path', 'sha256', 'count'))
        if ident != {'stream': stream, 'source_id': source_id, 'path': f'poc/fixtures/{folder}/{stream}s.jsonl', 'sha256': expected_hash, 'count': 26 if dataset == 'registered' and stream == 'log' else 27 if dataset == 'registered' else 6 if stream == 'log' else 5}:
            raise ValueError('source identity mismatch')
        if dataset == 'registered':
            continue
        batch = ingest_file(path, stream=stream, source_id=source_id, source_kind='SYNTHETIC', max_bytes=100_000, max_rows=100)
        if batch.counts['quarantined'] or batch.counts['accepted'] != batch.counts['input']:
            raise ValueError('source normalization mismatch')
        originals = [_json(line) for line in raw.splitlines()]
        if len(originals) != len(batch.records):
            raise ValueError('source coverage mismatch')
        for original, normalized in zip(originals, batch.records):
            row = {k: normalized[k] for k in ('record_id', 'source_id', 'event_time', 'quality_flags')}
            row['source_time'] = original['timestamp'] if row['event_time'] is None else None
            if stream == 'log':
                row.update(severity=normalized['severity'], message_redacted=normalized['message_redacted'])
            else:
                row.update(metric_name=normalized['metric_name'], entity=normalized['service'], value=normalized['value'], unit=normalized['unit'])
            row['evidence_ref'] = 'w08-' + row['record_id']
            result[stream].append(row)
    if dataset == 'registered':
        loaded = load_fixture()
        _exact(loaded, ('log', 'metric', 'manifest'))
        result = {s: loaded[s] for s in ('log', 'metric')}
    for stream in ('log', 'metric'):
        if type(result[stream]) is not list or len(result[stream]) != config['input_identity'][stream]['count']:
            raise ValueError('source row count mismatch')
    return result


def load_run(dataset, *, run_root=RUN_ROOT):
    """Validate full producer run against independent anchors and fresh fixture normalization."""
    if dataset not in RUNS:
        raise ValueError('unknown dataset')
    run_id, manifest_hash, config_hash, normalized_hash, expected_count = RUNS[dataset]
    for name, digest in SOURCE_HASHES.items():
        _read(ROOT / name, digest)
    config_path = ROOT / 'poc/contracts' / ('w08-point-rule-config.json' if dataset == 'registered' else 'w08-point-rule-controls-config.json')
    config = _json(_read(config_path, config_hash))
    _exact(config, ('status', 'contract_version', 'recipe_id', 'rule_version', 'data_kind', 'fixture_id', 'input_identity', 'normalization', 'rules', 'output', 'fit'))
    if (config['status'] != 'APPROVED_LOCAL_DEVELOPMENT_ONLY' or config['contract_version'] != CONTRACT or config['recipe_id'] != RECIPE or config['rule_version'] != 'w08-point-rule-v0.1' or config['data_kind'] != 'SYNTHETIC' or config['fixture_id'] != ('w08-synthetic-v1' if dataset == 'registered' else 'w08-point-positive-controls-v1') or config['fit'] != {'kind': 'none', 'seed': None, 'model_version': None, 'split': None, 'calibration': None}):
        raise ValueError('recipe mismatch')
    if config['normalization'] != {'loader': 'poc.ingestion.w08_fixture.load_fixture', 'loader_source_sha256': SOURCE_HASHES['poc/ingestion/w08_fixture.py'], 'normalizer_source_sha256': SOURCE_HASHES['poc/ingestion/pipeline.py']}:
        raise ValueError('normalizer mismatch')
    if config['rules'] != {'log': {'feature': 'severity', 'allowed': ['INFO', 'WARN', 'ERROR', 'CRITICAL'], 'flagged_if_in': ['ERROR', 'CRITICAL'], 'unknown_reason': 'unknown-severity'}, 'metric': {'metric_name': 'request_rate', 'unit': 'requests_per_second', 'feature': 'value', 'comparator': '>=', 'threshold': 100.0, 'missing_reason': 'missing-value'}}:
        raise ValueError('rule mismatch')
    if config['output'] != {'run_root': 'poc/reports/w08/point_rule/runs/' + dataset, 'ledger_name': 'status_ledger.json', 'public_name': 'public_projection.json', 'manifest_name': 'manifest.json', 'unit_id_pattern': 'w08-point-v1:{stream}:{record_id}', 'method': 'rule_only', 'canonical_complete': False}:
        raise ValueError('output mismatch')
    identity = config['input_identity']
    _exact(identity, ('log', 'metric', 'normalized_sha256', 'expected_total'))
    rows = _sources(dataset, config)
    if (identity['expected_total'] != expected_count or identity['normalized_sha256'] != normalized_hash or _sha(_canonical(rows)) != normalized_hash or _sha(_canonical({'config_sha256': config_hash, 'normalized_sha256': normalized_hash, 'recipe_id': RECIPE, 'contract_version': CONTRACT})) != run_id):
        raise ValueError('run lineage mismatch')
    root = Path(run_root)
    for parent in (root, root / dataset, root / dataset / run_id):
        if parent.is_symlink():
            raise ValueError('unsafe run path')
    path = root / dataset / run_id
    if not path.is_dir() or {p.name for p in path.iterdir()} != {'manifest.json', 'status_ledger.json', 'public_projection.json'}:
        raise ValueError('run shape mismatch')
    manifest = _json(_read(path / 'manifest.json', manifest_hash if root == RUN_ROOT else None))
    _exact(manifest, ('contract_version', 'recipe_id', 'run_id', 'data_kind', 'rule_version', 'config_sha256', 'normalizer_source_sha256', 'loader_source_sha256', 'scorer_source_sha256', 'adapter_source_sha256', 'input_identity', 'counts', 'ledger_sha256', 'public_sha256'))
    shared = {'contract_version': CONTRACT, 'recipe_id': RECIPE, 'run_id': run_id, 'data_kind': 'SYNTHETIC'}
    if any(manifest[k] != v for k, v in (shared | {'rule_version': 'w08-point-rule-v0.1', 'config_sha256': config_hash, 'normalizer_source_sha256': SOURCE_HASHES['poc/ingestion/pipeline.py'], 'loader_source_sha256': SOURCE_HASHES['poc/ingestion/w08_fixture.py'], 'scorer_source_sha256': SOURCE_HASHES['poc/ml/w08_point_rule.py'], 'adapter_source_sha256': None, 'input_identity': identity}).items()):
        raise ValueError('manifest lineage mismatch')
    ledger = _json(_read(path / 'status_ledger.json', manifest['ledger_sha256']))
    public = _json(_read(path / 'public_projection.json', manifest['public_sha256']))
    _exact(ledger, (*shared, 'rows'))
    _exact(public, (*shared, 'rule_version', 'config_sha256', 'normalized_sha256', 'canonical_complete', 'items'))
    if any(ledger[k] != v or public[k] != v for k, v in shared.items()) or any(public[k] != v for k, v in {'rule_version': 'w08-point-rule-v0.1', 'config_sha256': config_hash, 'normalized_sha256': normalized_hash, 'canonical_complete': False}.items()):
        raise ValueError('public identity mismatch')
    expected_ledger, expected_public = [], []
    counts = {s: {'input': len(rows[s]), 'scored': 0, 'not_scoreable': 0, 'flagged': 0} for s in ('log', 'metric')}
    seen = set()
    for stream in ('log', 'metric'):
        for row in rows[stream]:
            rid = row['record_id']
            if type(rid) is not str or len(rid) != 64 or any(ch not in '0123456789abcdef' for ch in rid) or rid in seen or row['source_id'] != identity[stream]['source_id'] or row['evidence_ref'] != 'w08-' + rid:
                raise ValueError('record lineage mismatch')
            seen.add(rid)
            t = row['event_time']
            source_t = row['source_time']
            if (t is None) == (source_t is None) or type(row['quality_flags']) is not list or any(type(f) is not str for f in row['quality_flags']):
                raise ValueError('time provenance mismatch')
            parsed = datetime.fromisoformat(t if t is not None else source_t)
            if (parsed.tzinfo is not None and parsed.utcoffset() is not None) != (t is not None) or ('timestamp-without-timezone' in row['quality_flags']) != (t is None):
                raise ValueError('time quality mismatch')
            observed = row['severity'] if stream == 'log' else row['value']
            if stream == 'log':
                if observed is not None and type(observed) is not str or type(row['message_redacted']) is not str:
                    raise ValueError('log measurement mismatch')
                reason = 'unknown-severity' if observed not in ('INFO', 'WARN', 'ERROR', 'CRITICAL') else None
                flag = None if reason else observed in ('ERROR', 'CRITICAL')
            else:
                if row['metric_name'] != 'request_rate' or row['unit'] != 'requests_per_second' or (observed is not None and (type(observed) not in (int, float) or not math.isfinite(observed))):
                    raise ValueError('metric measurement mismatch')
                reason = 'missing-value' if observed is None else None
                flag = None if reason else observed >= 100.0
            component = None if reason else {'method': 'rule_only', 'feature': 'severity' if stream == 'log' else 'value', 'comparator': 'in' if stream == 'log' else '>=', 'threshold': ['ERROR', 'CRITICAL'] if stream == 'log' else 100.0, 'observed': observed, 'flagged': flag}
            item = {'stream': stream, 'source_id': row['source_id'], 'record_id': rid, 'unit_id': f'w08-point-v1:{stream}:{rid}', 'evidence_ref': row['evidence_ref'], 'event_time': t, 'source_time': source_t, 'timezone_status': 'unknown' if t is None else 'explicit', 'quality_flags': row['quality_flags'], 'status': 'not_scoreable' if reason else 'scored', 'reason': reason, 'flagged': flag, 'rule_component': component}
            expected_ledger.append(item)
            counts[stream][item['status']] += 1
            if flag:
                counts[stream]['flagged'] += 1
                expected_public.append({k: item[k] for k in ('unit_id', 'stream', 'source_id', 'record_id', 'event_time', 'source_time', 'timezone_status', 'quality_flags')} | {'unit_kind': 'message' if stream == 'log' else 'metric_point', 'method': 'rule_only', 'evidence_refs': [item['evidence_ref']], 'rule_component': {k: component[k] for k in ('method', 'feature', 'comparator', 'threshold', 'flagged')}})
    counts['total'] = {key: sum(counts[s][key] for s in ('log', 'metric')) for key in ('input', 'scored', 'not_scoreable', 'flagged')}
    if (type(ledger['rows']) is not list or _canonical(ledger['rows']) != _canonical(expected_ledger)
            or type(public['items']) is not list or _canonical(public['items']) != _canonical(expected_public)
            or _canonical(manifest['counts']) != _canonical(counts)):
        raise ValueError('producer semantics mismatch')
    return {'run_id': run_id, 'items': [{**item, 'flagged': True} for item in expected_public], 'rows': rows, 'counts': counts}


def router_for(*, controls=False):
    router = APIRouter(prefix='/api/w08/point-rule-v1')

    def checked(dataset):
        if dataset == 'controls' and not controls:
            raise HTTPException(403, detail='Control dataset disabled')
        try:
            return load_run(dataset)
        except (ValueError, OSError, KeyError, TypeError, OverflowError):
            raise HTTPException(503, detail='Point-rule source unavailable') from None

    def meta(result, dataset):
        return {'contract_version': CONTRACT, 'data_mode': 'SYNTHETIC', 'dataset': dataset,
                'run_id': result['run_id'], 'recipe_id': RECIPE, 'coverage_verified': True}

    @router.get('/filter-options')
    def filter_options(dataset: str = Query('registered', pattern='^(registered|controls)$'),
                       stream: str = Query('log', pattern='^(log|metric)$')):
        from .filter_options import build_options
        result = checked(dataset)
        return build_options(result['rows'][stream], stream=stream, dataset=dataset)

    @router.get('/anomalies')
    def anomalies(dataset: str = Query('registered', pattern='^(registered|controls)$'),
                  stream: str | None = Query(None, pattern='^(log|metric)$'), source_id: str | None = None,
                  start: str | None = None, end: str | None = None,
                  limit: int = Query(20, ge=1, le=100), cursor: str | None = None):
        result = checked(dataset)
        try:
            start_dt = datetime.fromisoformat(start) if start is not None else None
            end_dt = datetime.fromisoformat(end) if end is not None else None
            if any(d.tzinfo is None or d.utcoffset() is None for d in (start_dt, end_dt) if d is not None) or (start_dt is not None and end_dt is not None and start_dt >= end_dt):
                raise ValueError('invalid interval')
            if source_id is not None and source_id not in (result['rows']['log'][0]['source_id'], result['rows']['metric'][0]['source_id']):
                raise ValueError('invalid source')
            binding = _sha(_canonical([dataset, result['run_id'], stream, source_id, start, end, limit]))
            offset = 0
            if cursor is not None:
                token = _json(base64.urlsafe_b64decode(cursor + '=' * (-len(cursor) % 4)))
                _exact(token, ('binding', 'offset'))
                if token['binding'] != binding or type(token['offset']) is not int or token['offset'] < 0:
                    raise ValueError('invalid cursor')
                offset = token['offset']
            items = [item for item in result['items'] if (stream is None or item['stream'] == stream) and (source_id is None or item['source_id'] == source_id) and (start_dt is None and end_dt is None or item['event_time'] is not None and (start_dt is None or datetime.fromisoformat(item['event_time']) >= start_dt) and (end_dt is None or datetime.fromisoformat(item['event_time']) < end_dt))]
            if offset > len(items):
                raise ValueError('cursor out of range')
        except (ValueError, TypeError, OverflowError, UnicodeError, json.JSONDecodeError):
            raise HTTPException(400, detail='Invalid point-rule filter or cursor') from None
        page = items[offset:offset + limit]
        more = offset + limit < len(items)
        following = base64.urlsafe_b64encode(_canonical({'binding': binding, 'offset': offset + limit})).decode().rstrip('=') if more else None
        return {**meta(result, dataset), 'items': page, 'total': len(items), 'has_more': more, 'next_cursor': following}

    @router.get('/anomalies/{unit_id}')
    def detail(unit_id: str, dataset: str = Query('registered', pattern='^(registered|controls)$')):
        result = checked(dataset)
        for item in result['items']:
            if item['unit_id'] == unit_id:
                return item
        raise HTTPException(404, detail='Not found')

    @router.get('/evidence/{ref}')
    def evidence(ref: str, dataset: str = Query('registered', pattern='^(registered|controls)$')):
        result = checked(dataset)
        for item in result['items']:
            if item['evidence_refs'] == [ref]:
                for row in result['rows'][item['stream']]:
                    if row['evidence_ref'] == ref:
                        fields = ('severity', 'message_redacted') if item['stream'] == 'log' else ('metric_name', 'entity', 'value', 'unit')
                        return {**meta(result, dataset), 'available': True, 'reason': None, 'record': {k: row[k] for k in ('record_id', 'source_id', 'event_time', 'source_time', 'quality_flags', *fields)}}
        raise HTTPException(404, detail='Not found')

    return router
