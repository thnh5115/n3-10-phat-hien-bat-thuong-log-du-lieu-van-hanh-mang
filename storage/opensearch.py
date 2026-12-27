"""TLS-verified OpenSearch bulk indexing with per-item acknowledgement.

Callers checkpoint only after bulk() returns; a partial failure raises StorageError.
No raw exception/response/credentials are printed or included in errors.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import os
import re
import ssl
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

INDEX = re.compile(r'^n310-(logs|metrics|anomalies|phase2-public)$')
ID = re.compile(r'^[0-9a-f]{64}$')


class StorageError(Exception):
    pass


def _endpoint(url):
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
            or parsed.path not in ('', '/') or parsed.query or parsed.fragment
            or not (parsed.hostname == 'localhost' or parsed.hostname == '127.0.0.1'
                    or parsed.hostname == '::1' or '.' in parsed.hostname)):
        raise ValueError('invalid HTTPS OpenSearch endpoint')
    try:
        port = parsed.port
    except ValueError:
        raise ValueError('invalid OpenSearch port') from None
    if port is not None and not 1 <= port <= 65535:
        raise ValueError('invalid OpenSearch port')
    return url.rstrip('/')


def config_from_env():
    if os.environ.get('N310_OPENSEARCH_TLS_VERIFY', 'true').lower() != 'true':
        raise ValueError('TLS verification cannot be disabled')
    return OpenSearchWriter(os.environ['N310_OPENSEARCH_URL'],
        username=os.environ.get('N310_OPENSEARCH_USERNAME'),
        password=os.environ.get('N310_OPENSEARCH_PASSWORD'),
        ca_file=os.environ.get('N310_OPENSEARCH_CA_FILE'))


def _safelisted(document, properties):
    if type(document) is not dict or not set(document) <= set(properties):
        return False
    return all(_safelisted(document[key], properties[key]['properties'])
               for key in document if 'properties' in properties[key])


class OpenSearchWriter:
    def __init__(self, url, *, username=None, password=None, ca_file=None,
                 timeout=5, retries=2, transport=None, strict_ack=False):
        self.url = _endpoint(url)
        if bool(username) != bool(password):
            raise ValueError('username and password must be supplied together')
        if not (0 < timeout <= 30 and isinstance(retries, int) and 0 <= retries <= 3):
            raise ValueError('invalid timeout or retry bound')
        self.timeout, self.retries = timeout, retries
        self.strict_ack = strict_ack
        self.transport = transport or urlopen
        self.context = ssl.create_default_context(cafile=ca_file)
        self.auth = ('Basic ' + base64.b64encode(f'{username}:{password}'.encode()).decode()
                     if username else None)

    def bulk(self, index, documents):
        if not INDEX.fullmatch(index):
            raise ValueError('index must be allowlisted')
        if not isinstance(documents, list) or len(documents) > 500:
            raise ValueError('bulk limited to 500 documents')
        if not documents:
            return 0
        allowed = json.loads((Path(__file__).parent / ('mappings_' + index[5:] + '.json')).read_text(encoding='utf8'))['mappings']['properties']
        if any(not _safelisted(doc, allowed) for doc in documents):
            raise ValueError('unknown storage field')
        if index == 'n310-phase2-public':
            from poc.backend.app import RealAnomaly
            for doc in documents:
                RealAnomaly.model_validate(doc)
        if index in ('n310-anomalies', 'n310-phase2-public'):
            units = [doc.get('unit_id') if type(doc) is dict else None for doc in documents]
            if any(not isinstance(unit, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', unit) for unit in units):
                raise ValueError('invalid anomaly unit ID')
            ids = [hashlib.sha256(unit.encode()).hexdigest() for unit in units]
        else:
            ids = [doc.get('record_id') if type(doc) is dict else None for doc in documents]
            if any(not isinstance(i, str) or not ID.fullmatch(i) for i in ids):
                raise ValueError('invalid record IDs')
        if len(set(ids)) != len(ids):
            raise ValueError('duplicate IDs')
        pending = list(zip(ids, documents))
        for attempt in range(self.retries + 1):
            lines = []
            try:
                for identifier, doc in pending:
                    lines += [json.dumps({'index': {'_index': index, '_id': identifier}}),
                              json.dumps(doc, ensure_ascii=False, allow_nan=False)]
                payload = ('\n'.join(lines) + '\n').encode()
            except (ValueError, TypeError):
                raise ValueError('invalid JSON document') from None
            if len(payload) > 2_000_000:
                raise ValueError('bulk exceeds byte limit')
            headers = {'Content-Type': 'application/x-ndjson'}
            if self.auth:
                headers['Authorization'] = self.auth
            request = Request(self.url + '/_bulk', data=payload, headers=headers, method='POST')
            try:
                with self.transport(request, timeout=self.timeout, context=self.context) as response:
                    body = response.read(2_000_001)
                if len(body) > 2_000_000:
                    raise StorageError('bulk response exceeds limit')
                result = json.loads(body)
                items = result['items']
                if type(items) is not list or len(items) != len(pending) or type(result.get('errors')) is not bool:
                    raise StorageError('invalid bulk acknowledgement')
                failed = []
                for doc, item in zip(pending, items):
                    if self.strict_ack and (type(item) is not dict or set(item)!={'index'}
                            or type(item['index']) is not dict or item['index'].get('_id')!=doc[0]
                            or item['index'].get('_index')!=index or 'error' in item['index']
                            or item['index'].get('_shards',{}).get('failed',0)!=0):
                        raise StorageError('bulk acknowledgement identity mismatch')
                    status = item.get('index', {}).get('status') if type(item) is dict else None
                    if type(status) is not int:
                        raise StorageError('invalid bulk item status')
                    if status not in (200, 201):
                        if status not in (429, 502, 503, 504):
                            raise StorageError('permanent bulk item failure')
                        failed.append(doc)
                if bool(failed) != result['errors']:
                    raise StorageError('bulk error flag mismatch')
                if not failed:
                    return len(documents)
                pending = failed
            except (HTTPError, URLError, TimeoutError, OSError) as exc:
                if isinstance(exc, HTTPError) and exc.code not in (429, 502, 503, 504):
                    raise StorageError('permanent bulk HTTP failure') from None
            except (ValueError, KeyError, TypeError):
                raise StorageError('invalid bulk acknowledgement') from None
            if attempt < self.retries:
                time.sleep(min(0.1 * (2 ** attempt), 0.4))
        raise StorageError('bulk not fully acknowledged; no checkpoint permitted')


def main(argv=None):
    parser = argparse.ArgumentParser(description='Explicit local normalized JSONL -> HTTPS OpenSearch bulk')
    parser.add_argument('--input', required=True)
    parser.add_argument('--index', required=True, choices=('n310-logs', 'n310-metrics', 'n310-anomalies', 'n310-phase2-public'))
    args = parser.parse_args(argv)
    source = Path(args.input)
    if (not source.is_absolute() or source.is_symlink() or source.suffix != '.jsonl'
            or not source.is_file() or source.stat().st_size > 8_000_000):
        parser.error('input must be a bounded absolute local JSONL file')
    try:
        lines = source.read_text(encoding='utf8').splitlines()
        if len(lines) > 50_000:
            parser.error('row limit exceeded')
        writer = config_from_env()
        acknowledged = 0
        for offset in range(0, len(lines), 500):
            docs = [json.loads(line) for line in lines[offset:offset + 500]]
            acknowledged += writer.bulk(args.index, docs)
    except (ValueError, StorageError, OSError, KeyError, TypeError):
        parser.error('storage write failed; no complete-run checkpoint')
    print(json.dumps({'acknowledged': acknowledged}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
