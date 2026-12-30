"""Opt-in loopback custom log/metric upload & explorer API.

Isolated from registered W08 snapshots, frozen models, and private evaluation.
Accepts bounded JSONL/CSV and BGL/Zookeeper .log text (no server path/URL input).
"""
import base64
import binascii
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import re

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from poc.ingestion.pipeline import FIELDS, IDENT, KINDS, _field, _normalize, _pairs
from poc.storage.custom_intake import (
    CONTRACT_VERSION,
    INDEX_FOR_STREAM,
    RECORD_ID_RE,
    LOG_RULE_VERSION,
    evaluate_preview_rule,
)
from poc.storage.opensearch import StorageError

MAX_UPLOAD_BYTES = 2_000_000
MAX_UPLOAD_ROWS = 5_000
SAFE_FILENAME_RE = re.compile(r'^[A-Za-z0-9._-]{1,128}\.(?:jsonl|csv|log)$', re.IGNORECASE)
ALLOWED_REASONS = frozenset({
    'duplicate-key', 'nonfinite-json', 'missing-required-field', 'invalid-identifier',
    'unknown-field', 'missing-timestamp', 'invalid-timestamp', 'invalid-message',
    'invalid-value', 'nonfinite-value', 'invalid-row', 'invalid-raw-log-line',
})
PREVIEW_NOTICE = (
    'Log tải lên áp luật B W08 (severity ERROR/CRITICAL, phân biệt hoa thường); '
    'metric dùng quy tắc ngưỡng xem trước tùy chỉnh. Kết quả rule '
    'không phải Isolation Forest, mô hình đóng băng, sự cố hay nhãn sự thật.'
)


class UploadPayload(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

    filename: str = Field(min_length=5, max_length=134)
    format: str = Field(pattern='^(jsonl|csv|log)$')
    stream: str = Field(pattern='^(log|metric)$')
    source_id: str = Field(min_length=1, max_length=128)
    source_kind: str = Field(pattern='^(SYNTHETIC|PUBLIC_SYNTHETIC|PUBLIC_REAL|VNPT_AUTHORIZED)$')
    authorized_local: bool = False
    content: str = Field(min_length=1)


class MLAnalyzePayload(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

    stream: str = Field(pattern='^(log|metric)$')
    source_id: str = Field(min_length=1, max_length=128)
    quantile: float = 0.95
    metric_threshold: float = 100.0
    filter_mode: str = Field(default='flagged', pattern='^(all|iforest|hybrid|rule)$')
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0, le=5000)


def normalize_custom_text(
    content: str,
    *,
    fmt: str,
    stream: str,
    source_id: str,
    source_kind: str,
    authorized_local: bool = False,
    max_bytes: int = MAX_UPLOAD_BYTES,
    max_rows: int = MAX_UPLOAD_ROWS,
) -> dict:
    """Parse uploaded text, then canonicalize/redact using pinned pipeline rules."""
    if fmt not in ('jsonl', 'csv', 'log'):
        raise ValueError('format must be jsonl, csv or log')
    if fmt == 'log' and stream != 'log':
        raise ValueError('.log uploads support the log stream only')
    if stream not in ('log', 'metric') or source_kind not in KINDS:
        raise ValueError('invalid stream or source_kind')
    _field(source_id, required=True)
    if source_kind == 'VNPT_AUTHORIZED' and not authorized_local:
        raise ValueError('VNPT_AUTHORIZED requires explicit local authorization confirmation')
    raw_bytes = content.encode('utf-8')
    if not raw_bytes or len(raw_bytes) > max_bytes:
        raise ValueError(f'payload must be between 1 and {max_bytes} bytes')
    digest = hashlib.sha256(raw_bytes).hexdigest()
    text = content.lstrip('\ufeff')
    uploaded_at = datetime.now(timezone.utc).isoformat()

    detected_log_format = None
    if fmt == 'log':
        from .raw_log import detect_format, parse_line
        lines = text.splitlines()
        if len(lines) > max_rows:
            raise ValueError(f'input exceeds max row limit ({max_rows})')
        detected_log_format = detect_format(lines)
        rows = ((f'line:{i}', line) for i, line in enumerate(lines, 1))
    elif fmt == 'jsonl':
        rows = ((f'line:{i}', line) for i, line in enumerate(text.splitlines(), 1))
    else:
        reader = csv.DictReader(io.StringIO(text, newline=''), strict=True)
        if (reader.fieldnames is None
                or len(set(reader.fieldnames)) != len(reader.fieldnames)
                or not set(reader.fieldnames) <= FIELDS):
            raise ValueError('invalid CSV header; allowed columns: ' + ', '.join(sorted(FIELDS)))
        rows = ((f'row:{i}', row) for i, row in enumerate(reader, 2))

    records, quarantine = [], []
    counts = dict.fromkeys(('input', 'accepted', 'quarantined', 'skipped', 'duplicates'), 0)
    seen = set()
    try:
        for physical_locator, raw in rows:
            if counts['input'] >= max_rows:
                raise ValueError(f'input exceeds max row limit ({max_rows})')
            counts['input'] += 1
            if raw == '' or (isinstance(raw, str) and not raw.strip()):
                counts['skipped'] += 1
                continue
            try:
                if fmt == 'log':
                    row = parse_line(raw, detected_log_format)
                elif isinstance(raw, str):
                    row = json.loads(
                        raw,
                        object_pairs_hook=_pairs,
                        parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite-json')),
                    )
                else:
                    row = {k: (None if v == '' else v) for k, v in raw.items()}
                if type(row) is not dict:
                    raise ValueError('invalid-row')
                supplied = row.get('source_locator')
                locator = _field(supplied) if supplied is not None else physical_locator
                if locator in seen:
                    counts['duplicates'] += 1
                    continue
                record = _normalize(
                    row,
                    stream,
                    source_id,
                    source_kind,
                    digest,
                    locator,
                    public_unknown_unit=(source_kind == 'PUBLIC_REAL'),
                )
                record['source_time'] = row['timestamp'] if record['event_time'] is None else None
                record['uploaded_at'] = uploaded_at
                seen.add(locator)
                records.append(record)
                counts['accepted'] += 1
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                reason = str(exc) if str(exc) in ALLOWED_REASONS else 'invalid-row'
                quarantine.append({'locator': physical_locator, 'reason': reason})
                counts['quarantined'] += 1
    except csv.Error:
        raise ValueError('invalid CSV structure') from None

    return {
        'file_sha256': digest,
        'detected_log_format': detected_log_format,
        'records': records,
        'quarantine': quarantine,
        'counts': counts,
    }


def _parse_time_param(text: str | None) -> str | None:
    if text is None or text == '':
        return None
    try:
        parsed = datetime.fromisoformat(text.replace('Z', '+00:00'))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError()
        return parsed.astimezone(timezone.utc).isoformat()
    except ValueError:
        raise HTTPException(422, detail='Time must be timezone-aware ISO 8601') from None


def _encode_cursor(signature: str, offset: int) -> str:
    payload = json.dumps({'v': CONTRACT_VERSION, 's': signature, 'offset': offset}, separators=(',', ':'))
    return base64.urlsafe_b64encode(payload.encode()).decode().rstrip('=')


def _decode_cursor(cursor: str | None, signature: str) -> int:
    if cursor is None:
        return 0
    try:
        if len(cursor) > 512:
            raise ValueError()
        payload = json.loads(base64.urlsafe_b64decode(cursor + '=' * (-len(cursor) % 4)))
        if (type(payload) is not dict or set(payload) != {'v', 's', 'offset'}
                or payload['v'] != CONTRACT_VERSION or payload['s'] != signature
                or type(payload['offset']) is not int or payload['offset'] <= 0):
            raise ValueError()
        return payload['offset']
    except (ValueError, TypeError, KeyError, UnicodeError, binascii.Error, json.JSONDecodeError):
        raise HTTPException(422, detail='Invalid or stale cursor') from None


def _project_record(doc: dict, *, metric_threshold: float = 100.0) -> dict:
    item = dict(doc)
    if item.get('stream') == 'metric':
        item['entity'] = item.get('service') or item.get('host')
    item['evidence_ref'] = 'custom-' + item['record_id']
    item['preview_rule'] = evaluate_preview_rule(item, metric_threshold=metric_threshold)
    return item


def _upload_rule_summary(stream: str, records: list[dict]) -> dict:
    """Summarize only this ACKed batch, never previous uploads of the source."""
    scored = flagged = 0
    alerts = []
    for record in records:
        rule = evaluate_preview_rule(record)
        scored += int(rule['scoreable'])
        if rule['flagged'] is True:
            flagged += 1
            if len(alerts) < 50:
                alerts.append(_project_record(record))
    return {
        'scope': 'upload',
        'method': 'rule_only' if stream == 'log' else 'custom_preview_rule_only',
        'rule_version': LOG_RULE_VERSION if stream == 'log' else None,
        'input': len(records),
        'scored': scored,
        'not_scoreable': len(records) - scored,
        'flagged': flagged,
        'unflagged': scored - flagged,
        'alerts': alerts,
        'alerts_truncated': flagged > len(alerts),
    }


def router_for(store) -> APIRouter:
    router = APIRouter(prefix='/api/custom-intake/v1')

    @router.get('/capabilities')
    def capabilities():
        try:
            store.health()
            sources = store.list_sources()
        except StorageError:
            raise HTTPException(503, detail='Custom intake storage unavailable') from None
        return {
            'contract_version': CONTRACT_VERSION,
            'canonical_complete': False,
            'storage_backend': store.storage_backend,
            'indices': INDEX_FOR_STREAM,
            'max_bytes': MAX_UPLOAD_BYTES,
            'max_rows': MAX_UPLOAD_ROWS,
            'supported_formats': ['jsonl', 'csv', 'log'],
            'raw_log_formats': ['bgl', 'zookeeper'],
            'supported_kinds': sorted(KINDS),
            'sources': sources,
            'notice': PREVIEW_NOTICE,
        }

    @router.post('/uploads')
    def upload_file(payload: UploadPayload):
        if not SAFE_FILENAME_RE.fullmatch(payload.filename):
            raise HTTPException(422, detail='Filename must be a safe .jsonl, .csv or .log name without path separators')
        expected_ext = '.' + payload.format
        if not payload.filename.lower().endswith(expected_ext):
            raise HTTPException(422, detail=f'Filename extension must match format ({expected_ext})')
        if not IDENT.fullmatch(payload.source_id):
            raise HTTPException(422, detail='Invalid source_id identifier')
        try:
            normalized = normalize_custom_text(
                payload.content,
                fmt=payload.format,
                stream=payload.stream,
                source_id=payload.source_id,
                source_kind=payload.source_kind,
                authorized_local=payload.authorized_local,
            )
        except ValueError as exc:
            raise HTTPException(422, detail=str(exc)) from None

        try:
            stored = store.ingest_batch(payload.stream, normalized['records'])
        except StorageError:
            raise HTTPException(503, detail='Custom intake storage unavailable during ingest') from None
        except ValueError as exc:
            raise HTTPException(422, detail=str(exc)) from None

        if type(stored.get('acked')) is not int or stored['acked'] != len(normalized['records']):
            raise HTTPException(503, detail='Custom intake storage acknowledgement incomplete')

        counts = {**normalized['counts'], 'acked': stored['acked']}
        v2 = None
        if payload.stream == 'log':
            from .log_rules_v2 import analyze, summary
            v2 = summary(analyze(normalized['records']))
        return {
            'contract_version': CONTRACT_VERSION,
            'canonical_complete': False,
            'storage_backend': stored['storage_backend'],
            'index': stored['index'],
            'stream': payload.stream,
            'source_id': payload.source_id,
            'source_kind': payload.source_kind,
            'filename': payload.filename,
            'input_format': payload.format,
            'detected_log_format': normalized['detected_log_format'],
            'file_sha256': normalized['file_sha256'],
            'counts': counts,
            'rule_summary': _upload_rule_summary(payload.stream, normalized['records']),
            'rule_v2_summary': v2,
            'quarantine_preview': normalized['quarantine'][:50],
            'quarantine_truncated': len(normalized['quarantine']) > 50,
            'notice': PREVIEW_NOTICE,
        }

    @router.get('/filter-options')
    def filter_options(stream: str = Query('log', pattern='^(log|metric)$'),
                       source_id: str = Query(..., min_length=1, max_length=128)):
        if not IDENT.fullmatch(source_id):
            raise HTTPException(422, detail='Invalid source_id identifier')
        try:
            batch = store.query(stream, source_id=source_id, limit=MAX_UPLOAD_ROWS)
        except StorageError:
            raise HTTPException(503, detail='Custom intake storage unavailable') from None
        if batch['total'] > MAX_UPLOAD_ROWS or len(batch['items']) != batch['total']:
            raise HTTPException(422, detail='Filter choices require a complete source of at most 5000 records')
        if any(r.get('source_id') != source_id or r.get('stream') != stream for r in batch['items']):
            raise HTTPException(503, detail='Filter source identity unavailable')
        from .filter_options import build_options
        return build_options(batch['items'], stream=stream, source_id=source_id)

    @router.get('/rules-v2')
    def log_rules_v2(source_id: str = Query(..., min_length=1, max_length=128),
                     limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=5000)):
        if not IDENT.fullmatch(source_id):
            raise HTTPException(422, detail='Invalid source_id identifier')
        try:
            batch = store.query('log', source_id=source_id, limit=5000)
        except StorageError:
            raise HTTPException(503, detail='Custom intake storage unavailable') from None
        if batch['total'] > 5000 or len(batch['items']) != batch['total']:
            raise HTTPException(422, detail='V2 requires complete source scope of at most 5000 records')
        from .log_rules_v2 import analyze, summary
        try:
            analysis = analyze(batch['items'], scope='source')
        except ValueError:
            raise HTTPException(503, detail='V2 source identity unavailable') from None
        return {'source_id': source_id, 'storage_backend': store.storage_backend,
                'rule_v2_summary': summary(analysis), 'items': analysis['items'][offset:offset + limit],
                'total': len(analysis['items']), 'has_more': offset + limit < len(analysis['items'])}

    @router.get('/records')
    def list_records(
        stream: str = Query('log', pattern='^(log|metric)$'),
        source_id: str | None = Query(None, max_length=128),
        source_kind: str | None = Query(None, pattern='^(SYNTHETIC|PUBLIC_SYNTHETIC|PUBLIC_REAL|VNPT_AUTHORIZED)$'),
        start: str | None = Query(None, max_length=64),
        end: str | None = Query(None, max_length=64),
        keyword: str | None = Query(None, max_length=128),
        severity: str | None = Query(None, max_length=64),
        metric_name: str | None = Query(None, max_length=128),
        entity: str | None = Query(None, max_length=128),
        rule_only_flagged: bool = Query(False),
        metric_threshold: float = Query(100.0),
        limit: int = Query(20, ge=1, le=100),
        cursor: str | None = Query(None, max_length=512),
    ):
        if not math.isfinite(metric_threshold):
            raise HTTPException(422, detail='metric_threshold must be finite')
        start_iso = _parse_time_param(start)
        end_iso = _parse_time_param(end)
        if start_iso and end_iso and start_iso >= end_iso:
            raise HTTPException(422, detail='end must be after start')
        filters = [
            stream, source_id, source_kind, start_iso, end_iso,
            keyword, severity, metric_name, entity, rule_only_flagged, metric_threshold, limit,
        ]
        signature = hashlib.sha256(json.dumps(filters, sort_keys=True).encode()).hexdigest()
        offset = _decode_cursor(cursor, signature)
        try:
            result = store.query(
                stream,
                source_id=source_id,
                source_kind=source_kind,
                start=start_iso,
                end=end_iso,
                keyword=keyword,
                severity=severity,
                metric_name=metric_name,
                entity=entity,
                rule_only_flagged=rule_only_flagged,
                metric_threshold=metric_threshold,
                limit=limit,
                offset=offset,
            )
        except StorageError:
            raise HTTPException(503, detail='Custom intake storage unavailable') from None

        items = [_project_record(doc, metric_threshold=metric_threshold) for doc in result['items']]
        next_cursor = _encode_cursor(signature, result['next_offset']) if result['has_more'] else None
        return {
            'contract_version': CONTRACT_VERSION,
            'canonical_complete': False,
            'storage_backend': result['storage_backend'],
            'index': INDEX_FOR_STREAM[stream],
            'stream': stream,
            'items': items,
            'total': result['total'],
            'has_more': result['has_more'],
            'next_cursor': next_cursor,
            'metric_threshold': metric_threshold,
            'notice': PREVIEW_NOTICE,
        }

    @router.get('/records/{stream}/{record_id}')
    def record_detail(
        stream: str,
        record_id: str,
        metric_threshold: float = Query(100.0),
    ):
        if stream not in INDEX_FOR_STREAM or not RECORD_ID_RE.fullmatch(record_id):
            raise HTTPException(404, detail='Not found')
        if not math.isfinite(metric_threshold):
            raise HTTPException(422, detail='metric_threshold must be finite')
        try:
            doc = store.get_record(stream, record_id)
        except StorageError:
            raise HTTPException(503, detail='Custom intake storage unavailable') from None
        if doc is None:
            raise HTTPException(404, detail='Not found')
        return {
            'contract_version': CONTRACT_VERSION,
            'canonical_complete': False,
            'storage_backend': store.storage_backend,
            'index': INDEX_FOR_STREAM[stream],
            'record': _project_record(doc, metric_threshold=metric_threshold),
            'notice': PREVIEW_NOTICE,
        }

    @router.delete('/sources/{stream}/{source_id}')
    def delete_source(stream: str, source_id: str):
        if stream not in INDEX_FOR_STREAM or not IDENT.fullmatch(source_id):
            raise HTTPException(422, detail='Invalid stream or source_id')
        try:
            result = store.clear_source(stream, source_id)
        except StorageError:
            raise HTTPException(503, detail='Custom intake storage unavailable') from None
        return {
            'contract_version': CONTRACT_VERSION,
            'storage_backend': result['storage_backend'],
            'index': result['index'],
            'stream': stream,
            'source_id': source_id,
            'deleted': result['deleted'],
        }

    @router.post('/analyze-ml')
    def analyze_ml(payload: MLAnalyzePayload):
        if not IDENT.fullmatch(payload.source_id):
            raise HTTPException(422, detail='Invalid source_id identifier')
        from poc.ml.custom_iforest import analyze_custom_records
        try:
            records = store.fetch_source_records(payload.stream, payload.source_id, max_rows=MAX_UPLOAD_ROWS)
        except StorageError:
            raise HTTPException(503, detail='Custom intake storage unavailable') from None
        if not records:
            raise HTTPException(404, detail='Không tìm thấy bản ghi nào cho nguồn đã chọn')
        try:
            analyzed = analyze_custom_records(
                payload.stream,
                records,
                quantile=payload.quantile,
                metric_threshold=payload.metric_threshold,
            )
        except ValueError as exc:
            raise HTTPException(422, detail=str(exc)) from None

        all_items = analyzed['items']
        if payload.filter_mode == 'iforest':
            filtered = [r for r in all_items if r['ml_analysis']['iforest'] and r['ml_analysis']['iforest']['flagged']]
        elif payload.filter_mode == 'rule':
            filtered = [r for r in all_items if r['ml_analysis']['rule']['flagged']]
        elif payload.filter_mode == 'hybrid':
            filtered = [r for r in all_items if r['ml_analysis']['hybrid_or_flagged']]
        else:
            filtered = all_items

        # Sort highest IF anomaly score first when viewing ML anomalies
        filtered.sort(
            key=lambda r: (
                -(r['ml_analysis']['iforest']['score'] if r['ml_analysis']['iforest'] else -1.0),
                r['record_id'],
            )
        )
        sliced = filtered[payload.offset:payload.offset + payload.limit]
        return {
            'contract_version': CONTRACT_VERSION,
            'canonical_complete': False,
            'storage_backend': store.storage_backend,
            'index': INDEX_FOR_STREAM[payload.stream],
            'stream': payload.stream,
            'source_id': payload.source_id,
            'model_id': analyzed['model_id'],
            'feature_names': analyzed['feature_names'],
            'quantile': analyzed['quantile'],
            'if_threshold': analyzed['if_threshold'],
            'mad_threshold': analyzed['mad_threshold'],
            'mad_zero_policy': analyzed['mad_zero_policy'],
            'counts': analyzed['counts'],
            'filter_mode': payload.filter_mode,
            'filtered_total': len(filtered),
            'has_more': payload.offset + len(sliced) < len(filtered),
            'items': sliced,
            'notice': (
                'Phân tích ML khám phá cục bộ (Isolation Forest > ngưỡng phân vị + Median/MAD > ngưỡng, tách riêng với Rule >=). '
                'Không thay thế mô hình đã đóng băng của dự án, không phải nhãn sự thật hay nguyên nhân gốc (RCA).'
            ),
        }

    @router.get('/export/{stream}/{source_id}')
    def export_canonical(stream: str, source_id: str):
        if stream not in INDEX_FOR_STREAM or not IDENT.fullmatch(source_id):
            raise HTTPException(422, detail='Invalid stream or source_id')
        try:
            records = store.fetch_source_records(stream, source_id, max_rows=MAX_UPLOAD_ROWS)
        except StorageError:
            raise HTTPException(503, detail='Custom intake storage unavailable') from None
        if not records:
            raise HTTPException(404, detail='Source not found')
        return {
            'contract_version': CONTRACT_VERSION,
            'canonical_complete': False,
            'storage_backend': store.storage_backend,
            'index': INDEX_FOR_STREAM[stream],
            'stream': stream,
            'source_id': source_id,
            'count': len(records),
            'items': records,
        }

    return router
