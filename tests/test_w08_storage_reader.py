import json
import pytest
from poc.storage.query import PublicRealReader
from poc.storage.opensearch import OpenSearchWriter, StorageError
from poc.backend.app import REAL_EXPORTS


def test_validated_duplicate_real_hits_are_rejected():
    doc = json.loads((REAL_EXPORTS / 'anomalies.json').read_text(encoding='utf8'))['items'][0]
    payload = {'timed_out': False, '_shards': {'total': 1, 'successful': 1, 'failed': 0},
               'hits': {'hits': [{'_source': doc}, {'_source': doc}]}}
    reader = PublicRealReader(OpenSearchWriter('https://localhost:9200', transport=lambda *a, **k: Response(json.dumps(payload).encode())))
    with pytest.raises(StorageError):
        reader.query()


class Response:
    def __init__(self, body):
        self.body = body
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass
    def read(self, size):
        return self.body


@pytest.mark.parametrize('payload', [
    {'timed_out': False, '_shards': {'total': 2, 'successful': 1, 'failed': 1}, 'hits': {'hits': []}},
    {'timed_out': False, '_shards': {'total': 2, 'successful': 2, 'failed': 0}, 'hits': {'hits': [{'_source': {}}, {'_source': {}}]}},
    {'timed_out': True, '_shards': {'total': 1, 'successful': 1, 'failed': 0}, 'hits': {'hits': []}},
])
def test_query_rejects_incomplete_or_duplicate_hits(payload):
    client = PublicRealReader(OpenSearchWriter('https://localhost:9200', transport=lambda *a, **k: Response(json.dumps(payload).encode())))
    with pytest.raises(StorageError):
        client.query()


def test_query_rejects_duplicate_json_keys():
    body = b'{"timed_out":false,"timed_out":false,"_shards":{"total":1,"successful":1,"failed":0},"hits":{"hits":[]}}'
    client = PublicRealReader(OpenSearchWriter('https://localhost:9200', transport=lambda *a, **k: Response(body)))
    with pytest.raises(StorageError):
        client.query()
