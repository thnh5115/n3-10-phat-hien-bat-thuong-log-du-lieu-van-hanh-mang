"""Local W08 read-only explorer; bounded immutable in-process snapshot."""
import base64
import binascii
import hashlib
import json
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Query

VERSION = 'n310-w08-local-v1'


def _time(text):
    if text is None:
        return None
    try:
        value = datetime.fromisoformat(text.replace('Z', '+00:00'))
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError()
        return value.astimezone(timezone.utc)
    except ValueError:
        raise HTTPException(422, detail='Time must be timezone-aware ISO 8601') from None


def _cursor_decode(cursor, signature, size):
    if cursor is None:
        return 0
    try:
        if len(cursor) > 512:
            raise ValueError()
        payload = json.loads(base64.urlsafe_b64decode(cursor + '=' * (-len(cursor) % 4)))
        if (type(payload) is not dict or set(payload) != {'v', 's', 'offset'}
                or payload['v'] != VERSION or payload['s'] != signature
                or type(payload['offset']) is not int or not 0 < payload['offset'] < size):
            raise ValueError()
        return payload['offset']
    except (ValueError, TypeError, KeyError, UnicodeError, binascii.Error, json.JSONDecodeError):
        raise HTTPException(422, detail='Invalid or stale cursor') from None


def _cursor_encode(signature, offset):
    return base64.urlsafe_b64encode(json.dumps({'v': VERSION, 's': signature, 'offset': offset},
                                               separators=(',', ':')).encode()).decode().rstrip('=')


def router_for(docs, *, real_mode=False, query_mode=False, snapshot_reader=None):
    router = APIRouter(prefix='/api/w08')
    if query_mode:
        logs, metrics, anomalies = (), (), ()
    else:
        from poc.ingestion.w08_fixture import load_fixture
        fixture = load_fixture()
        logs, metrics = fixture['log'], fixture['metric']
        anomalies = tuple(doc for doc in docs if doc['flagged'])
    mode = 'SYNTHETIC'  # measurements are always own synthetic fixtures, never real data
    snapshot = hashlib.sha256(json.dumps([logs, metrics, anomalies], sort_keys=True,
                                      ensure_ascii=False).encode()).hexdigest()
    registry = {item['evidence_ref']: item for item in (*logs, *metrics)}
    for anomaly in anomalies:
        for ref in anomaly['evidence_refs']:
            registry.setdefault(ref, None)  # registered anomaly ref without safe record lineage

    def available():
        if snapshot_reader is not None:
            try:
                fixture = snapshot_reader.read_fixture()
                return fixture['log'], fixture['metric'], {r['evidence_ref']:r for r in (*fixture['log'],*fixture['metric'])}
            except Exception:
                raise HTTPException(503, detail='Registered W08 live storage unavailable') from None
        if query_mode:
            raise HTTPException(503, detail='W08 explorer unavailable in live-query mode')
        return logs, metrics, registry

    @router.get('/filter-options')
    def filter_options(stream: str = Query('log', pattern='^(log|metric)$')):
        from .filter_options import build_options
        current_logs, current_metrics, _ = available()
        return build_options(current_logs if stream == 'log' else current_metrics, stream=stream)

    def page(rows, kind, limit, cursor, filters, *, data_mode=mode):
        signature = hashlib.sha256(json.dumps([VERSION, snapshot, kind, filters, limit],
                                              sort_keys=True).encode()).hexdigest()
        offset = _cursor_decode(cursor, signature, len(rows))
        portion = rows[offset:offset + limit]
        more = offset + len(portion) < len(rows)
        return {'items': portion, 'contract_version': VERSION, 'data_mode': data_mode,
                'next_cursor': _cursor_encode(signature, offset + len(portion)) if more else None,
                'has_more': more, 'total': len(rows),
                **({'storage_backend':'OPENSEARCH'} if snapshot_reader is not None else {})}

    def interval(start, end):
        a, b = _time(start), _time(end)
        if a and b and a >= b:
            raise HTTPException(422, detail='end must be after start')
        return a, b

    def select(rows, start, end):
        a, b = interval(start, end)
        if a is None and b is None:
            return rows
        return [r for r in rows if r.get('event_time') is not None
                and (a is None or _time(r['event_time']) >= a)
                and (b is None or _time(r['event_time']) < b)]

    @router.get('/logs')
    def list_logs(source_id: str | None = Query(None, max_length=128),
                  start: str | None = Query(None, max_length=64), end: str | None = Query(None, max_length=64),
                  keyword: str | None = Query(None, max_length=128),
                  severity: str | None = Query(None, max_length=64),
                  limit: int = Query(20, ge=1, le=100), cursor: str | None = Query(None, max_length=512)):
        logs, _, _ = available()
        rows = select(logs, start, end)
        rows = [r for r in rows if (source_id is None or r['source_id'] == source_id)
                and (severity is None or r['severity'] == severity)
                and (keyword is None or keyword.casefold() in r['message_redacted'].casefold())]
        return page(rows, 'logs', limit, cursor, [source_id, start, end, keyword, severity])

    @router.get('/logs/{record_id}')
    def log_detail(record_id: str):
        logs, _, _ = available()
        for r in logs:
            if r['record_id'] == record_id:
                return r
        raise HTTPException(404, detail='Not found')

    @router.get('/metrics')
    def list_metrics(source_id: str | None = Query(None, max_length=128),
                     metric_name: str | None = Query(None, max_length=128),
                     entity: str | None = Query(None, max_length=128),
                     start: str | None = Query(None, max_length=64), end: str | None = Query(None, max_length=64),
                     limit: int = Query(20, ge=1, le=100), cursor: str | None = Query(None, max_length=512)):
        _, metrics, _ = available()
        rows = select(metrics, start, end)
        rows = [r for r in rows if (source_id is None or r['source_id'] == source_id)
                and (metric_name is None or r['metric_name'] == metric_name)
                and (entity is None or r['entity'] == entity)]
        return page(rows, 'metrics', limit, cursor, [source_id, metric_name, entity, start, end])

    @router.get('/evidence/{ref}')
    def evidence(ref: str):
        _, _, registry = available()
        if ref not in registry:
            raise HTTPException(404, detail='Not found')
        record = registry[ref]
        return {'available': record is not None, 'reason': None if record is not None else 'safe-record-unavailable',
                'record': record}

    @router.get('/anomalies')
    def list_anomalies(stream: str | None = Query(None, pattern='^(log|metric)$'),
                       source_id: str | None = Query(None, max_length=128),
                       start: str | None = Query(None, max_length=64), end: str | None = Query(None, max_length=64),
                       limit: int = Query(20, ge=1, le=100), cursor: str | None = Query(None, max_length=512)):
        available()
        a, b = interval(start, end)
        def event(doc):
            return doc.get('event_time') or doc.get('window', {}).get('start')
        selected = []
        for doc in anomalies:
            time = event(doc)
            if stream is not None and doc['stream'] != stream:
                continue
            if source_id is not None and (doc.get('source_id') or doc['provenance']['source']) != source_id:
                continue
            if a or b:
                if time is None:
                    continue
                value = _time(time)
                if (a and value < a) or (b and value >= b):
                    continue
            selected.append(doc)
        return page(selected, 'anomalies', limit, cursor, [stream, source_id, start, end],
                    data_mode='PUBLIC_REAL' if real_mode else 'SYNTHETIC')

    @router.get('/anomalies/{unit_id}')
    def anomaly_detail(unit_id: str):
        available()
        for doc in anomalies:
            if doc['unit_id'] == unit_id:
                return doc
        raise HTTPException(404, detail='Not found')

    return router
