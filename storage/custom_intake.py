"""Isolated custom log/metric storage backends (OpenSearch TLS or local SQLite).

Strictly separated from registered W08 snapshots (n310-logs / n310-metrics).
Never falls back silently from OpenSearch to SQLite, and refuses foreign indices.
"""
import base64
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import sqlite3
import ssl
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener

from poc.backend.schedule import state_root
from poc.storage.opensearch import StorageError
from poc.storage.w08_snapshot import NoRedirect

CONTRACT_VERSION = 'n310-custom-intake-v1'
OWNER_TAG = 'n310-custom-intake-v1'
INDEX_FOR_STREAM = {'log': 'n310-custom-logs', 'metric': 'n310-custom-metrics'}
RECORD_ID_RE = re.compile(r'^[0-9a-f]{64}$')
# Same case-sensitive log contract as contracts/w08-point-rule-config.json.
# Keep the frozen W08 producer/config/fixtures unchanged.
LOG_RULE_VERSION = 'w08-point-rule-v0.1'
LOG_ALLOWED_SEVERITIES = frozenset({'INFO', 'WARN', 'ERROR', 'CRITICAL'})
LOG_RULE_SEVERITIES = frozenset({'ERROR', 'CRITICAL'})

LOG_MAPPING = {
    'settings': {'number_of_shards': 1, 'number_of_replicas': 0},
    'mappings': {
        'dynamic': 'strict',
        '_meta': {'owner': OWNER_TAG},
        'properties': {
            'record_id': {'type': 'keyword'},
            'source_id': {'type': 'keyword'},
            'source_kind': {'type': 'keyword'},
            'source_file_sha256': {'type': 'keyword'},
            'source_locator': {'type': 'keyword'},
            'stream': {'type': 'keyword'},
            'event_time': {'type': 'date', 'format': 'strict_date_optional_time'},
            'source_time': {'type': 'keyword'},
            'timezone_status': {'type': 'keyword'},
            'quality_flags': {'type': 'keyword'},
            'host': {'type': 'keyword'},
            'service': {'type': 'keyword'},
            'severity': {'type': 'keyword'},
            'message_redacted': {
                'type': 'text',
                'fields': {'raw': {'type': 'keyword', 'ignore_above': 4096}},
            },
            'uploaded_at': {'type': 'date', 'format': 'strict_date_optional_time'},
        },
    },
}

METRIC_MAPPING = {
    'settings': {'number_of_shards': 1, 'number_of_replicas': 0},
    'mappings': {
        'dynamic': 'strict',
        '_meta': {'owner': OWNER_TAG},
        'properties': {
            'record_id': {'type': 'keyword'},
            'source_id': {'type': 'keyword'},
            'source_kind': {'type': 'keyword'},
            'source_file_sha256': {'type': 'keyword'},
            'source_locator': {'type': 'keyword'},
            'stream': {'type': 'keyword'},
            'event_time': {'type': 'date', 'format': 'strict_date_optional_time'},
            'source_time': {'type': 'keyword'},
            'timezone_status': {'type': 'keyword'},
            'quality_flags': {'type': 'keyword'},
            'host': {'type': 'keyword'},
            'service': {'type': 'keyword'},
            'metric_name': {'type': 'keyword'},
            'value': {'type': 'double'},
            'unit': {'type': 'keyword'},
            'uploaded_at': {'type': 'date', 'format': 'strict_date_optional_time'},
        },
    },
}

MAPPINGS = {'log': LOG_MAPPING, 'metric': METRIC_MAPPING}


def _escape_wildcard(value: str) -> str:
    return value.replace('\\', '\\\\').replace('*', '\\*').replace('?', '\\?')


def evaluate_preview_rule(record: dict, *, metric_threshold: float = 100.0) -> dict:
    """W08 B log semantics; metrics retain the configurable custom preview."""
    stream = record.get('stream')
    if stream == 'log':
        severity = record.get('severity')
        scoreable = isinstance(severity, str) and severity in LOG_ALLOWED_SEVERITIES
        flagged = severity in LOG_RULE_SEVERITIES if scoreable else None
        return {
            'method': 'rule_only',
            'rule_version': LOG_RULE_VERSION,
            'feature': 'severity',
            'comparator': 'in',
            'threshold': sorted(LOG_RULE_SEVERITIES),
            'observed': severity,
            'flagged': flagged,
            'scoreable': scoreable,
            'status': 'scored' if scoreable else 'not_scoreable',
            'reason': None if scoreable else 'unknown-severity',
        }
    value = record.get('value')
    scoreable = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    flagged = bool(scoreable and float(value) >= float(metric_threshold))
    return {
        'method': 'custom_preview_rule_only',
        'feature': 'value',
        'comparator': '>=',
        'threshold': float(metric_threshold),
        'observed': float(value) if scoreable else None,
        'flagged': flagged,
        'scoreable': scoreable,
    }


def _parse_iso_utc(text: str | None) -> datetime | None:
    if text is None:
        return None
    dt = datetime.fromisoformat(text.replace('Z', '+00:00'))
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError('timezone-aware ISO 8601 required')
    return dt.astimezone(timezone.utc)


def _validate_docs(stream: str, documents: list[dict]) -> list[dict]:
    if stream not in INDEX_FOR_STREAM:
        raise ValueError('invalid stream')
    allowed = set(MAPPINGS[stream]['mappings']['properties'])
    seen = set()
    validated = []
    for doc in documents:
        if type(doc) is not dict or not set(doc) <= allowed:
            raise ValueError('unknown custom document field')
        rid = doc.get('record_id')
        if not isinstance(rid, str) or not RECORD_ID_RE.fullmatch(rid):
            raise ValueError('invalid record_id')
        if doc.get('stream') != stream:
            raise ValueError('stream mismatch')
        if rid in seen:
            continue
        seen.add(rid)
        validated.append(doc)
    return validated


class OpenSearchCustomStore:
    """Dedicated TLS OpenSearch reader/writer for n310-custom-{logs,metrics}."""

    storage_backend = 'OPENSEARCH'

    def __init__(self, url: str, ca_file: Path, secret_file: Path, *, timeout: int = 10):
        parsed = urlsplit(url)
        if (parsed.scheme != 'https' or parsed.hostname not in ('127.0.0.1', 'localhost')
                or parsed.port != 9200 or parsed.path or parsed.query or parsed.fragment or parsed.username):
            raise ValueError('Custom OpenSearch requires HTTPS loopback:9200')
        self.url = url.rstrip('/')
        self.secret_file = Path(secret_file)
        self.timeout = timeout
        self.opener = build_opener(
            ProxyHandler({}),
            HTTPSHandler(context=ssl.create_default_context(cafile=str(ca_file))),
            NoRedirect(),
        )

    def _auth_header(self) -> str:
        password = self.secret_file.read_text(encoding='utf8').strip()
        if not password:
            raise StorageError('missing local credentials')
        return 'Basic ' + base64.b64encode(('admin:' + password).encode()).decode()

    def _request(self, method: str, path: str, body=None, *, content_type: str = 'application/json'):
        if body is None:
            data = None
        elif isinstance(body, (bytes, bytearray)):
            data = bytes(body)
        else:
            data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode('utf-8')
        req = Request(
            self.url + path,
            method=method,
            data=data,
            headers={'Authorization': self._auth_header(), 'Content-Type': content_type},
        )
        try:
            with self.opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read(10_000_001)
        except HTTPError:
            raise
        except (URLError, TimeoutError, OSError):
            raise StorageError('OpenSearch request failed') from None
        if len(raw) > 10_000_000:
            raise StorageError('oversized OpenSearch response')
        return json.loads(raw.decode('utf-8'))

    def health(self) -> dict:
        try:
            data = self._request('GET', '/_cluster/health')
        except HTTPError:
            raise StorageError('OpenSearch health check failed') from None
        if data.get('timed_out') is not False or data.get('status') not in ('green', 'yellow'):
            raise StorageError('OpenSearch cluster unhealthy')
        return {'status': data['status'], 'cluster_name': data.get('cluster_name')}

    def _ensure_index(self, stream: str, *, create: bool) -> bool:
        index = INDEX_FOR_STREAM[stream]
        try:
            info = self._request('GET', '/' + index)
        except HTTPError as exc:
            if exc.code != 404:
                raise StorageError('Failed to inspect custom index') from None
            if not create:
                return False
            try:
                created = self._request('PUT', '/' + index, MAPPINGS[stream])
            except HTTPError:
                raise StorageError('Failed to create custom index') from None
            if created.get('acknowledged') is not True:
                raise StorageError('Custom index creation not acknowledged')
            return True
        meta = info.get(index, {}).get('mappings', {}).get('_meta')
        if meta != {'owner': OWNER_TAG}:
            raise StorageError('Refusing foreign index ownership mismatch')
        return True

    def ingest_batch(self, stream: str, documents: list[dict]) -> dict:
        validated = _validate_docs(stream, documents)
        index = INDEX_FOR_STREAM[stream]
        if not validated:
            return {'acked': 0, 'index': index, 'storage_backend': self.storage_backend}
        self._ensure_index(stream, create=True)
        acked = 0
        for start in range(0, len(validated), 500):
            chunk = validated[start:start + 500]
            lines = []
            for doc in chunk:
                lines.append(json.dumps({'index': {'_index': index, '_id': doc['record_id']}}, separators=(',', ':')))
                lines.append(json.dumps(doc, ensure_ascii=False, allow_nan=False, separators=(',', ':')))
            ndjson = ('\n'.join(lines) + '\n').encode('utf-8')
            if len(ndjson) > 4_000_000:
                raise StorageError('bulk payload exceeds bound')
            try:
                res = self._request('POST', '/_bulk?refresh=wait_for', ndjson, content_type='application/x-ndjson')
            except HTTPError:
                raise StorageError('OpenSearch bulk write rejected') from None
            items = res.get('items')
            if res.get('errors') is not False or not isinstance(items, list) or len(items) != len(chunk):
                raise StorageError('OpenSearch bulk acknowledgement incomplete')
            for doc, item in zip(chunk, items):
                meta = item.get('index') if isinstance(item, dict) else None
                if (not isinstance(meta, dict) or meta.get('_index') != index
                        or meta.get('_id') != doc['record_id']
                        or meta.get('status') not in (200, 201)
                        or 'error' in meta
                        or meta.get('_shards', {}).get('failed', 0) != 0):
                    raise StorageError('OpenSearch bulk item identity mismatch')
            acked += len(chunk)
        return {'acked': acked, 'index': index, 'storage_backend': self.storage_backend}

    def query(
        self,
        stream: str,
        *,
        source_id: str | None = None,
        source_kind: str | None = None,
        start: str | None = None,
        end: str | None = None,
        keyword: str | None = None,
        severity: str | None = None,
        metric_name: str | None = None,
        entity: str | None = None,
        rule_only_flagged: bool = False,
        metric_threshold: float = 100.0,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        if stream not in INDEX_FOR_STREAM:
            raise ValueError('invalid stream')
        index = INDEX_FOR_STREAM[stream]
        if not self._ensure_index(stream, create=False):
            return {'items': [], 'total': 0, 'has_more': False, 'next_offset': None, 'storage_backend': self.storage_backend}
        filters = []
        if source_id:
            filters.append({'term': {'source_id': source_id}})
        if source_kind:
            filters.append({'term': {'source_kind': source_kind}})
        if start or end:
            rng = {}
            if start:
                rng['gte'] = _parse_iso_utc(start).isoformat()
            if end:
                rng['lt'] = _parse_iso_utc(end).isoformat()
            filters.append({'range': {'event_time': rng}})
        if stream == 'log':
            if severity:
                filters.append({'term': {'severity': severity}})
            if keyword:
                filters.append({'wildcard': {'message_redacted.raw': {'value': f'*{_escape_wildcard(keyword)}*', 'case_insensitive': True}}})
            if rule_only_flagged:
                filters.append({'terms': {'severity': sorted(LOG_RULE_SEVERITIES)}})
        else:
            if metric_name:
                filters.append({'term': {'metric_name': metric_name}})
            if entity:
                filters.append({'bool': {'should': [{'term': {'service': entity}}, {'term': {'host': entity}}], 'minimum_should_match': 1}})
            if rule_only_flagged:
                filters.append({'range': {'value': {'gte': float(metric_threshold)}}})

        body = {
            'query': {'bool': {'filter': filters}} if filters else {'match_all': {}},
            'from': offset,
            'size': limit,
            'track_total_hits': True,
            'sort': [
                {'event_time': {'order': 'asc', 'missing': '_last'}},
                {'record_id': {'order': 'asc'}},
            ],
        }
        try:
            res = self._request('POST', f'/{index}/_search', body)
        except HTTPError:
            raise StorageError('OpenSearch search failed') from None
        shards = res.get('_shards', {})
        if (res.get('timed_out') is not False or shards.get('failed', 1) != 0
                or shards.get('successful') != shards.get('total') or shards.get('total', 0) < 1):
            raise StorageError('OpenSearch partial or timed-out query')
        total_info = res.get('hits', {}).get('total', {})
        total = int(total_info.get('value', 0))
        hits = res.get('hits', {}).get('hits', [])
        items = [h['_source'] for h in hits if h.get('_index') == index]
        has_more = offset + len(items) < total
        return {
            'items': items,
            'total': total,
            'has_more': has_more,
            'next_offset': offset + len(items) if has_more else None,
            'storage_backend': self.storage_backend,
        }

    def get_record(self, stream: str, record_id: str) -> dict | None:
        if stream not in INDEX_FOR_STREAM or not RECORD_ID_RE.fullmatch(record_id):
            return None
        if not self._ensure_index(stream, create=False):
            return None
        index = INDEX_FOR_STREAM[stream]
        try:
            res = self._request('GET', f'/{index}/_doc/{quote(record_id, safe="")}')
        except HTTPError as exc:
            if exc.code == 404:
                return None
            raise StorageError('OpenSearch get failed') from None
        if not res.get('found') or res.get('_index') != index:
            return None
        return res.get('_source')

    def list_sources(self) -> list[dict]:
        sources = []
        for stream, index in INDEX_FOR_STREAM.items():
            if not self._ensure_index(stream, create=False):
                continue
            body = {
                'size': 0,
                'aggs': {
                    'by_source': {
                        'terms': {'field': 'source_id', 'size': 200},
                        'aggs': {
                            'by_kind': {'terms': {'field': 'source_kind', 'size': 10}},
                        },
                    }
                },
            }
            try:
                res = self._request('POST', f'/{index}/_search', body)
            except HTTPError:
                raise StorageError('OpenSearch source aggregation failed') from None
            shards = res.get('_shards', {})
            if res.get('timed_out') is not False or shards.get('failed', 1) != 0:
                raise StorageError('OpenSearch partial aggregation')
            for bucket in res.get('aggregations', {}).get('by_source', {}).get('buckets', []):
                for kind_bucket in bucket.get('by_kind', {}).get('buckets', []):
                    sources.append({
                        'stream': stream,
                        'index': index,
                        'source_id': bucket['key'],
                        'source_kind': kind_bucket['key'],
                        'count': int(kind_bucket['doc_count']),
                    })
        sources.sort(key=lambda r: (r['stream'], r['source_id'], r['source_kind']))
        return sources

    def fetch_source_records(self, stream: str, source_id: str, *, max_rows: int = 5000) -> list[dict]:
        if stream not in INDEX_FOR_STREAM:
            raise ValueError('invalid stream')
        if not self._ensure_index(stream, create=False):
            return []
        collected = []
        offset = 0
        while offset < max_rows:
            page_size = min(500, max_rows - offset)
            res = self.query(stream, source_id=source_id, limit=page_size, offset=offset)
            collected.extend(res['items'])
            if not res['has_more'] or not res['items']:
                break
            offset += len(res['items'])
        return collected

    def clear_source(self, stream: str, source_id: str) -> dict:
        if stream not in INDEX_FOR_STREAM:
            raise ValueError('invalid stream')
        index = INDEX_FOR_STREAM[stream]
        if not self._ensure_index(stream, create=False):
            return {'deleted': 0, 'index': index, 'storage_backend': self.storage_backend}
        deleted = 0
        for _ in range(100):
            try:
                found = self._request(
                    'POST',
                    f'/{index}/_search',
                    {'query': {'term': {'source_id': source_id}}, 'size': 500, '_source': False, 'track_total_hits': True},
                )
            except HTTPError:
                raise StorageError('OpenSearch delete lookup failed') from None
            hits = found.get('hits', {}).get('hits', [])
            if not hits:
                break
            lines = [json.dumps({'delete': {'_index': index, '_id': h['_id']}}, separators=(',', ':')) for h in hits]
            ndjson = ('\n'.join(lines) + '\n').encode('utf-8')
            try:
                res = self._request('POST', '/_bulk?refresh=wait_for', ndjson, content_type='application/x-ndjson')
            except HTTPError:
                raise StorageError('OpenSearch bulk delete failed') from None
            if res.get('errors') is not False:
                raise StorageError('OpenSearch bulk delete incomplete')
            deleted += len(hits)
            if len(hits) < 500:
                break
        return {'deleted': deleted, 'index': index, 'storage_backend': self.storage_backend}


class SqliteCustomStore:
    """Project-confined SQLite fallback store when running without OpenSearch."""

    storage_backend = 'LOCAL_SQLITE'

    def __init__(self, root: Path):
        self.root = state_root(root, create=True)
        self.db = self.root / 'custom-intake-v1.sqlite3'
        if self.db.is_symlink():
            raise ValueError('unsafe database path')
        with self._connect() as con:
            con.executescript('''
                CREATE TABLE IF NOT EXISTS custom_records (
                    stream TEXT NOT NULL,
                    record_id TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    source_kind TEXT NOT NULL,
                    event_time TEXT,
                    payload TEXT NOT NULL,
                    PRIMARY KEY (stream, record_id)
                );
                CREATE INDEX IF NOT EXISTS idx_custom_stream_source
                    ON custom_records (stream, source_id);
            ''')

    @contextmanager
    def _connect(self):
        con = sqlite3.connect(self.db, timeout=5)
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA busy_timeout=5000')
        try:
            with con:
                yield con
        finally:
            con.close()

    def health(self) -> dict:
        with self._connect() as con:
            con.execute('SELECT 1').fetchone()
        return {'status': 'ok', 'storage_backend': self.storage_backend}

    def ingest_batch(self, stream: str, documents: list[dict]) -> dict:
        validated = _validate_docs(stream, documents)
        index = INDEX_FOR_STREAM[stream]
        if not validated:
            return {'acked': 0, 'index': index, 'storage_backend': self.storage_backend}
        with self._connect() as con:
            con.executemany(
                'INSERT OR REPLACE INTO custom_records '
                '(stream, record_id, source_id, source_kind, event_time, payload) '
                'VALUES (?, ?, ?, ?, ?, ?)',
                [
                    (
                        stream,
                        doc['record_id'],
                        doc['source_id'],
                        doc['source_kind'],
                        doc.get('event_time'),
                        json.dumps(doc, ensure_ascii=False, allow_nan=False),
                    )
                    for doc in validated
                ],
            )
        return {'acked': len(validated), 'index': index, 'storage_backend': self.storage_backend}

    def query(
        self,
        stream: str,
        *,
        source_id: str | None = None,
        source_kind: str | None = None,
        start: str | None = None,
        end: str | None = None,
        keyword: str | None = None,
        severity: str | None = None,
        metric_name: str | None = None,
        entity: str | None = None,
        rule_only_flagged: bool = False,
        metric_threshold: float = 100.0,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        if stream not in INDEX_FOR_STREAM:
            raise ValueError('invalid stream')
        start_dt = _parse_iso_utc(start) if start else None
        end_dt = _parse_iso_utc(end) if end else None
        with self._connect() as con:
            rows = con.execute(
                'SELECT payload FROM custom_records WHERE stream = ?', (stream,)
            ).fetchall()
        docs = [json.loads(r['payload']) for r in rows]
        filtered = []
        for doc in docs:
            if source_id and doc.get('source_id') != source_id:
                continue
            if source_kind and doc.get('source_kind') != source_kind:
                continue
            if start_dt or end_dt:
                ev = doc.get('event_time')
                if not ev:
                    continue
                ev_dt = _parse_iso_utc(ev)
                if start_dt and ev_dt < start_dt:
                    continue
                if end_dt and ev_dt >= end_dt:
                    continue
            if stream == 'log':
                if severity and doc.get('severity') != severity:
                    continue
                if keyword and keyword.casefold() not in (doc.get('message_redacted') or '').casefold():
                    continue
            else:
                if metric_name and doc.get('metric_name') != metric_name:
                    continue
                if entity and entity not in (doc.get('service'), doc.get('host')):
                    continue
            if rule_only_flagged:
                if not evaluate_preview_rule(doc, metric_threshold=metric_threshold)['flagged']:
                    continue
            filtered.append(doc)
        filtered.sort(key=lambda d: (d.get('event_time') is None, d.get('event_time') or '', d['record_id']))
        total = len(filtered)
        portion = filtered[offset:offset + limit]
        has_more = offset + len(portion) < total
        return {
            'items': portion,
            'total': total,
            'has_more': has_more,
            'next_offset': offset + len(portion) if has_more else None,
            'storage_backend': self.storage_backend,
        }

    def get_record(self, stream: str, record_id: str) -> dict | None:
        if stream not in INDEX_FOR_STREAM or not RECORD_ID_RE.fullmatch(record_id):
            return None
        with self._connect() as con:
            row = con.execute(
                'SELECT payload FROM custom_records WHERE stream = ? AND record_id = ?',
                (stream, record_id),
            ).fetchone()
        return json.loads(row['payload']) if row else None

    def list_sources(self) -> list[dict]:
        with self._connect() as con:
            rows = con.execute(
                'SELECT stream, source_id, source_kind, COUNT(*) AS cnt '
                'FROM custom_records GROUP BY stream, source_id, source_kind '
                'ORDER BY stream, source_id, source_kind'
            ).fetchall()
        return [
            {
                'stream': r['stream'],
                'index': INDEX_FOR_STREAM[r['stream']],
                'source_id': r['source_id'],
                'source_kind': r['source_kind'],
                'count': int(r['cnt']),
            }
            for r in rows
        ]

    def fetch_source_records(self, stream: str, source_id: str, *, max_rows: int = 5000) -> list[dict]:
        res = self.query(stream, source_id=source_id, limit=max_rows, offset=0)
        return res['items']

    def clear_source(self, stream: str, source_id: str) -> dict:
        if stream not in INDEX_FOR_STREAM:
            raise ValueError('invalid stream')
        with self._connect() as con:
            cur = con.execute(
                'DELETE FROM custom_records WHERE stream = ? AND source_id = ?',
                (stream, source_id),
            )
            deleted = cur.rowcount
        return {'deleted': int(deleted), 'index': INDEX_FOR_STREAM[stream], 'storage_backend': self.storage_backend}


def local_custom_opensearch_store(ca_file=None, secret_file=None) -> OpenSearchCustomStore:
    state = Path(__file__).resolve().parents[1] / '.phase2-opensearch'
    return OpenSearchCustomStore(
        'https://127.0.0.1:9200',
        ca_file or state / 'opensearch-2.19.8/config/root-ca.pem',
        secret_file or state / 'admin.secret',
    )
