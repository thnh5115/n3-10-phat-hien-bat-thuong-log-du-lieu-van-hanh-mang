"""Opt-in HTTPS OpenSearch public-real read adapter; no default network access."""
import json
import os
import re
from urllib.request import Request
from urllib.error import HTTPError, URLError

from poc.storage.opensearch import OpenSearchWriter, StorageError

INDEX = 'n310-phase2-public'


def reader_from_env():
    if os.environ.get('N310_OPENSEARCH_TLS_VERIFY', 'true').lower() != 'true':
        raise ValueError('TLS verification cannot be disabled')
    writer = OpenSearchWriter(os.environ['N310_OPENSEARCH_URL'],
                              username=os.environ.get('N310_OPENSEARCH_USERNAME'),
                              password=os.environ.get('N310_OPENSEARCH_PASSWORD'),
                              ca_file=os.environ.get('N310_OPENSEARCH_CA_FILE'))
    return PublicRealReader(writer)


class PublicRealReader:
    def __init__(self, connection: OpenSearchWriter):
        self.connection = connection

    def query(self, *, stream=None, limit=20, unit_id=None):
        if stream not in (None, 'log', 'metric') or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('invalid query')
        if unit_id is not None and (not isinstance(unit_id, str) or not re.fullmatch(r'(bgl_2k|nab_speed_7578)_[0-9]+', unit_id)):
            return []
        terms = [{'term': {'data_kind': 'PUBLIC_REAL'}}, {'term': {'flagged': True}}]
        if stream:
            terms.append({'term': {'stream': stream}})
        if unit_id:
            terms.append({'term': {'unit_id': unit_id}})
        body = json.dumps({'size': limit, 'query': {'bool': {'filter': terms}},
                           'sort': [{'source_time': 'desc'}, {'unit_id': 'asc'}]}).encode()
        headers = {'Content-Type': 'application/json'}
        if self.connection.auth:
            headers['Authorization'] = self.connection.auth
        request = Request(self.connection.url + '/' + INDEX + '/_search', data=body,
                          headers=headers, method='POST')
        try:
            with self.connection.transport(request, timeout=self.connection.timeout,
                                           context=self.connection.context) as response:
                data = response.read(2_000_001)
            if len(data) > 2_000_000:
                raise ValueError('oversize response')
            def unique(pairs):
                result = {}
                for key, value in pairs:
                    if key in result:
                        raise ValueError('duplicate JSON key')
                    result[key] = value
                return result
            payload = json.loads(data, object_pairs_hook=unique,
                                 parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite')))
            shards = payload.get('_shards') if type(payload) is dict else None
            if (type(payload) is not dict or payload.get('timed_out') is not False
                    or type(shards) is not dict or type(shards.get('total')) is not int
                    or shards['total'] < 1 or type(shards.get('successful')) is not int
                    or shards['successful'] != shards['total'] or type(shards.get('failed')) is not int
                    or shards['failed'] != 0 or shards.get('failures')):
                raise ValueError('unreliable search result')
            hits = payload['hits']['hits']
            if type(hits) is not list or len(hits) > limit:
                raise ValueError('invalid hit count')
            from poc.backend.app import RealAnomaly
            docs = [RealAnomaly.model_validate(hit['_source']).model_dump() for hit in hits]
            if len({d['unit_id'] for d in docs}) != len(docs):
                raise ValueError('duplicate search hits')
            if any(not d['flagged'] or (stream and d['stream'] != stream)
                   or (unit_id and d['unit_id'] != unit_id) for d in docs):
                raise ValueError('unfiltered result')
            return docs
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            raise StorageError('OpenSearch query unavailable or invalid') from None
