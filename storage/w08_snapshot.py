"""Read the complete registered W08 snapshot from verified loopback OpenSearch."""
import base64
import hashlib
import json
from pathlib import Path
import ssl
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPSHandler, ProxyHandler, HTTPRedirectHandler

from poc.ingestion.pipeline import ingest_file
from poc.ingestion.w08_fixture import load_fixture, ROOT, REGISTERED
from poc.storage.opensearch import StorageError


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise StorageError('redirect refused')


class W08SnapshotReader:
    def __init__(self, url, ca_file, secret_file):
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or parsed.hostname not in ('127.0.0.1', 'localhost') or parsed.port != 9200 or parsed.path or parsed.query or parsed.fragment or parsed.username:
            raise ValueError('W08 storage requires HTTPS loopback:9200')
        self.url = url
        self.secret_file = Path(secret_file)
        self.opener = build_opener(ProxyHandler({}), HTTPSHandler(context=ssl.create_default_context(cafile=str(ca_file))), NoRedirect())

    def request(self, method, path, body=None):
        password = self.secret_file.read_text(encoding='utf8').strip()
        if not password:
            raise StorageError('missing local credentials')
        auth = base64.b64encode(('admin:' + password).encode()).decode()
        req = Request(self.url + path, method=method, data=None if body is None else json.dumps(body, allow_nan=False).encode(),
                      headers={'Authorization': 'Basic ' + auth, 'Content-Type': 'application/json'})
        with self.opener.open(req, timeout=5) as response:
            payload = response.read(2_000_001)
        if len(payload) > 2_000_000:
            raise StorageError('oversized storage response')
        def pairs(items):
            result = {}
            for key, value in items:
                if key in result:
                    raise ValueError('duplicate storage key')
                result[key] = value
            return result
        return json.loads(payload, object_pairs_hook=pairs, parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite')))

    def read_fixture(self):
        try:
            projection = load_fixture()
            for stream, (name, source) in REGISTERED.items():
                expected = ingest_file(ROOT / name, stream=stream, source_id=source, source_kind='SYNTHETIC', max_rows=100, max_bytes=100_000).records
                by_id = {row['record_id']: row for row in expected}
                digest = hashlib.sha256(json.dumps(by_id, sort_keys=True, allow_nan=False).encode()).hexdigest()
                index = 'n310-' + stream + 's'
                mapping = self.request('GET', '/' + index)
                if set(mapping) != {index} or mapping[index]['mappings']['_meta'] != {'owner':'n310-w08-local','sha256':digest}:
                    raise ValueError('unregistered storage snapshot')
                result = self.request('POST', '/' + index + '/_search', {'query':{'match_all':{}}, 'size':100, 'track_total_hits':True})
                hits = result['hits']['hits']
                shards = result['_shards']
                if (result['timed_out'] is not False or shards['failed'] != 0 or shards['successful'] != shards['total']
                        or shards['total'] < 1 or result['hits']['total'] != {'value':len(expected),'relation':'eq'}
                        or len(hits) != len(expected) or any(h['_index'] != index for h in hits)):
                    raise ValueError('incomplete snapshot')
                stored = {h['_id']:h['_source'] for h in hits}
                if len(stored) != len(expected) or json.dumps(stored, sort_keys=True, allow_nan=False) != json.dumps(by_id, sort_keys=True, allow_nan=False):
                    raise ValueError('snapshot contents differ')
                # Projection order and unknown source_time are immutable source metadata.
                # All measurement/message fields are read from the validated database rows.
                for row in projection[stream]:
                    doc = stored[row['record_id']]
                    for key in row.keys() & doc.keys():
                        row[key] = doc[key]
                    if stream == 'metric':
                        row['entity'] = doc['service']
            return projection
        except Exception:
            raise StorageError('Registered W08 OpenSearch snapshot unavailable') from None


def local_reader(ca_file=None, secret_file=None):
    state = Path(__file__).resolve().parents[1] / '.phase2-opensearch'
    return W08SnapshotReader('https://127.0.0.1:9200', ca_file or state/'opensearch-2.19.8/config/root-ca.pem', secret_file or state/'admin.secret')
