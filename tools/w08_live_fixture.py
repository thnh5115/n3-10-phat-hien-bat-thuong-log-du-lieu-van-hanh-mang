"""Run via python -m poc.tools.w08_live_fixture against the local W08 node only."""
from pathlib import Path
import argparse
import json
import hashlib
import os
import ssl
import time
from urllib.error import HTTPError
from urllib.request import ProxyHandler, HTTPSHandler, build_opener

from poc.ingestion.pipeline import ingest_file
from poc.ingestion.w08_fixture import REGISTERED, ROOT
from poc.storage.opensearch import OpenSearchWriter
from poc.tools.w08_opensearch_client import NoRedirect, _request, run

POC = Path(__file__).resolve().parents[1]
STATE = POC / '.phase2-opensearch'
URL = 'https://127.0.0.1:9200'
CA = STATE / 'opensearch-2.19.8/config/root-ca.pem'
SECRET = STATE / 'admin.secret'


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def batch(stream):
    name, source = REGISTERED[stream]
    records = ingest_file(ROOT / name, stream=stream, source_id=source,
                          source_kind='SYNTHETIC', max_rows=100, max_bytes=100_000).records
    require(len(records) == {'log': 26, 'metric': 27}[stream], 'unexpected input')
    docs = {row['record_id']: row for row in records}
    require(len(records) == len(docs), 'duplicate ids')
    identity = hashlib.sha256(json.dumps(docs, sort_keys=True, allow_nan=False).encode()).hexdigest()
    return docs, {'owner': 'n310-w08-local', 'sha256': identity}


def confirm(index, docs, meta):
    mapping = _request('GET', '/' + index)
    require(set(mapping) == {index} and mapping[index]['mappings']['_meta'] == meta, 'foreign index')
    res = _request('POST', f'/{index}/_search',
                   {'query': {'match_all': {}}, 'size': 100, 'track_total_hits': True})
    require(res['timed_out'] is False and res['_shards']['failed'] == 0, 'partial query')
    hits = res['hits']['hits']
    require(res['hits']['total'] == {'value': len(docs), 'relation': 'eq'}
            and len(hits) == len(docs) and all(h['_index'] == index for h in hits)
            and {h['_id']: h['_source'] for h in hits} == docs, 'record identity mismatch')
    return mapping[index]['settings']['index']['uuid']


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['seed', 'readback'])
    mode = parser.parse_args().mode
    os.environ.update(N310_OPENSEARCH_URL=URL, N310_OPENSEARCH_CA_FILE=str(CA),
                      N310_OPENSEARCH_SECRET_FILE=str(SECRET))
    context = ssl.create_default_context(cafile=str(CA))
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context), NoRedirect())
    try:
        with opener.open(URL + '/_cluster/health', timeout=5):
            raise ValueError('anonymous access')
    except HTTPError as error:
        if error.code != 401:
            raise
    health = run('health')
    require(health['cluster_name'] == 'n310-local' and health['number_of_nodes'] == 1
            and health['status'] in ('green', 'yellow') and not health['timed_out'], 'health')
    report = dict(mode=mode, anonymous=401, health=health['status'], cluster=health['cluster_name'])
    run('read')
    run('query')
    report['smoke_hits'] = 1
    def send(request, *, timeout, context):
        require(request.full_url == URL + '/_bulk', 'unexpected bulk route')
        return opener.open(request, timeout=timeout)

    if mode == 'seed':
        writer = OpenSearchWriter(URL, username='admin', password=SECRET.read_text().strip(),
                                  ca_file=str(CA), transport=send, retries=0)
    for stream in REGISTERED:
        docs, meta = batch(stream)
        index = f'n310-{stream}s'
        stats = dict(count=len(docs), **meta)
        if mode == 'seed':
            template = json.loads((POC / 'storage' / f'mappings_{stream}s.json').read_bytes())
            template['mappings']['_meta'] = meta
            template['settings'] = {'number_of_shards': 1, 'number_of_replicas': 0}
            # PUT index must acknowledge fresh creation. Never overwrite existing indices.
            try:
                current = _request('GET', '/' + index)
            except HTTPError as error:
                if error.code != 404:
                    raise
                require(_request('PUT', '/' + index, template)['acknowledged'] is True, 'create')
            else:
                require(current[index]['mappings']['_meta'] == meta, 'foreign index')
                prior = _request('POST', '/' + index + '/_search', {'query': {'match_all': {}}, 'size': 100, 'track_total_hits': True})
                require(prior['timed_out'] is False and prior['_shards']['failed'] == 0
                        and prior['hits']['total']['relation'] == 'eq'
                        and prior['hits']['total']['value'] == len(prior['hits']['hits']), 'incomplete prior records')
                require(all(hit['_id'] in docs and hit['_source'] == docs[hit['_id']] for hit in prior['hits']['hits']), 'foreign document')
            stats['acked'] = writer.bulk(index, list(docs.values()))
            require(stats['acked'] == len(docs), 'bulk count')
            time.sleep(2)  # Default index refresh, no extra administrative privilege.
        stats['uuid'] = confirm(index, docs, meta)
        report[index] = stats
    print(json.dumps(report, sort_keys=True))


if __name__ == '__main__':
    main()
