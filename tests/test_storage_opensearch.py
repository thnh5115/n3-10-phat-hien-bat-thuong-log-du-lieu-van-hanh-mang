import json
from urllib.error import HTTPError, URLError
from io import BytesIO

import pytest

from poc.storage.opensearch import OpenSearchWriter, StorageError, config_from_env


class Response:
    def __init__(self, payload):
        self.payload = payload
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass
    def read(self, size=-1):
        return json.dumps(self.payload).encode()


def test_bulk_uses_deterministic_ids_and_only_acknowledges_item_success():
    requests = []
    def transport(request, timeout, context):
        requests.append(request)
        return Response({'errors': False, 'items': [{'index': {'status': 201}}]})
    writer = OpenSearchWriter('https://localhost:9200', transport=transport)
    document = {'record_id': 'a' * 64, 'stream': 'log', 'message_redacted': 'safe'}
    assert writer.bulk('n310-logs', [document]) == 1
    assert json.loads(requests[0].data.splitlines()[0])['index']['_id'] == document['record_id']
    assert requests[0].full_url.endswith('/_bulk')


def test_bulk_partial_error_never_checkpoint_and_retry_only_transient():
    calls = []
    def transport(request, timeout, context):
        calls.append(request)
        if len(calls) == 1:
            return Response({'errors': True, 'items': [{'index': {'status': 429}}]})
        return Response({'errors': False, 'items': [{'index': {'status': 200}}]})
    writer = OpenSearchWriter('https://localhost:9200', transport=transport, retries=1)
    assert writer.bulk('n310-logs', [{'record_id': 'b'*64}]) == 1
    assert len(calls) == 2
    bad = OpenSearchWriter('https://localhost:9200', transport=lambda *a: Response({'errors': True, 'items': [{'index': {'status': 400}}]}), retries=2)
    with pytest.raises(StorageError):
        bad.bulk('n310-logs', [{'record_id': 'b'*64}])


def test_anomaly_unit_id_is_deterministic_and_mappings_strict():
    from pathlib import Path
    writer = OpenSearchWriter('https://localhost:9200', transport=lambda *a, **k: Response({'errors': False, 'items': [{'index': {'status': 201}}]}))
    assert writer.bulk('n310-anomalies', [{'unit_id': 'unit-1', 'stream': 'log'}]) == 1
    root = Path(__file__).resolve().parents[1] / 'storage'
    for name in ('logs', 'metrics', 'anomalies'):
        mapping = json.loads((root / f'mappings_{name}.json').read_text())['mappings']
        assert mapping['dynamic'] == 'strict'
        assert not {'label', 'truth', 'private'} & mapping['properties'].keys()


def test_private_or_unknown_fields_rejected_before_network():
    def forbidden(*args, **kwargs):
        raise AssertionError('network must not be reached')
    writer = OpenSearchWriter('https://localhost:9200', transport=forbidden)
    with pytest.raises(ValueError):
        writer.bulk('n310-logs', [{'record_id': 'a'*64, 'label': 1}])
    with pytest.raises(ValueError):
        writer.bulk('n310-anomalies', [{'unit_id': 'x', 'truth': 1}])


def test_storage_cli_bulk_from_normalized_file(tmp_path, monkeypatch):
    from poc.storage import opensearch
    source = tmp_path / 'normalized.jsonl'
    source.write_text(json.dumps({'record_id': 'a'*64, 'stream': 'log'}) + '\n')
    requests = []
    writer = OpenSearchWriter('https://localhost:9200', transport=lambda request, **kw: (requests.append(request) or Response({'errors': False, 'items': [{'index': {'status': 201}}]})))
    monkeypatch.setattr(opensearch, 'config_from_env', lambda: writer)
    assert opensearch.main(['--input', str(source), '--index', 'n310-logs']) == 0
    assert len(requests) == 1


def test_rejects_unsafe_endpoint_index_or_tls_disable(monkeypatch):
    with pytest.raises(ValueError):
        OpenSearchWriter('http://remote:9200')
    with pytest.raises(ValueError):
        OpenSearchWriter('https://localhost:9200').bulk('../admin', [{'record_id': 'a'*64}])
    monkeypatch.setenv('N310_OPENSEARCH_URL', 'https://localhost:9200')
    monkeypatch.setenv('N310_OPENSEARCH_TLS_VERIFY', 'false')
    with pytest.raises(ValueError):
        config_from_env()
