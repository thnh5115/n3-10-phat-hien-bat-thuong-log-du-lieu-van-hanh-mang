"""Independent W08 contract negatives. No live service or evaluation labels."""
import copy
import json
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from poc.backend.app import create_app, REAL_EXPORTS, load_public
from poc.storage.query import PublicRealReader
from poc.storage.opensearch import OpenSearchWriter


@pytest.fixture
def client():
    with TestClient(create_app(REAL_EXPORTS / 'anomalies.json')) as c:
        yield c


def walk(c, route, **params):
    result, cursor = [], None
    for _ in range(300):
        response = c.get('/api/w08/' + route, params={**params, **({'cursor': cursor} if cursor else {})})
        assert response.status_code == 200, response.text
        page = response.json()
        result.extend(page['items'])
        if not page['has_more']:
            assert page['next_cursor'] is None
            assert len(result) == page['total']
            return result
        assert page['next_cursor'] and page['next_cursor'] != cursor
        cursor = page['next_cursor']
    pytest.fail('pagination cycle')


@pytest.mark.parametrize('route,count,key', [('logs',26,'record_id'),('metrics',27,'record_id'),('anomalies',208,'unit_id')])
def test_all_pages_details_evidence_and_modes(client, route, count, key):
    rows = walk(client, route, limit=7)
    assert len(rows) == len({r[key] for r in rows}) == count
    assert client.get('/api/w08/' + route).json()['data_mode'] == ('PUBLIC_REAL' if route == 'anomalies' else 'SYNTHETIC')
    for r in rows:
        if route != 'metrics':
            assert client.get('/api/w08/' + route + '/' + r[key]).json() == r
        if route == 'anomalies':
            assert client.get('/anomalies/' + r[key]).json() == r
            refs = r['evidence_refs']
        else:
            refs = [r['evidence_ref']]
        for ref in refs:
            body = client.get('/api/w08/evidence/' + quote(ref, safe='')).json()
            assert body == ({'available':False,'reason':'safe-record-unavailable','record':None} if route == 'anomalies' else {'available':True,'reason':None,'record':r})


@pytest.mark.parametrize('route', ['logs','metrics','anomalies'])
@pytest.mark.parametrize('params', [ {'limit':0}, {'limit':101}, {'limit':-1}, {'limit':'x'}, {'cursor':'!!'}, {'cursor':'x'*513}, {'start':'2026-12-20T00:00:00'}, {'start':'nonsense'}, {'start':'2026-12-20T00:00:00Z','end':'2026-12-20T00:00:00Z'}, {'start':'2026-12-21T00:00:00Z','end':'2026-12-20T00:00:00Z'} ])
def test_bounds_and_time(client, route, params):
    assert client.get('/api/w08/' + route, params=params).status_code == 422


@pytest.mark.parametrize('route', ['logs','metrics','anomalies'])
def test_cursor_binding(client, route):
    first = client.get('/api/w08/' + route, params={'limit':1}).json()
    cursor = first['next_cursor']
    for change in ({'limit':2}, {'source_id':'unknown'}, {'start':'2000-01-01T00:00:00Z'}):
        assert client.get('/api/w08/' + route, params={'limit':1,'cursor':cursor,**change}).status_code == 422
    other = 'metrics' if route != 'metrics' else 'logs'
    assert client.get('/api/w08/' + other, params={'limit':1,'cursor':cursor}).status_code == 422


def test_exact_log_filters_and_halfopen(client):
    rows = walk(client, 'logs', limit=100)
    for filters in ({'source_id':'w08-log'}, {'source_id':'none'}, {'keyword':'SYNTHETIC'}, {'keyword':'error OR *'}, {'severity':rows[0]['severity']}, {'severity':'none'}):
        expected = [r for r in rows if all((v.casefold() in r['message_redacted'].casefold()) if k == 'keyword' else r[k] == v for k,v in filters.items())]
        assert walk(client, 'logs', limit=100, **filters) == expected
    subset = walk(client, 'logs', limit=100, start='2026-12-20T00:00:00Z', end='2026-12-20T00:02:00Z')
    from datetime import datetime
    assert [datetime.fromisoformat(r['event_time']) for r in subset] == [datetime.fromisoformat(t) for t in ('2026-12-20T00:00:00Z','2026-12-20T00:01:00Z')]
    assert client.get('/api/w08/logs',params={'keyword':'x'*129}).status_code == 422


def test_measurements_exact_and_unknown_timezone(client):
    rows = walk(client,'metrics',limit=100)
    raw = [json.loads(line) for line in (REAL_EXPORTS.parents[1]/'fixtures'/'w08'/'metrics.jsonl').read_text().splitlines()]
    assert [r['value'] for r in rows] == [r.get('value') for r in raw]
    assert all(r['unit'] == 'requests_per_second' and 'components' not in r for r in rows)
    assert sum(r['value'] is None for r in rows) == 1
    assert sum(r['event_time'] is None for r in rows) == 1
    unknown = next(r for r in rows if r['event_time'] is None)
    assert unknown['source_time'] and 'timestamp-without-timezone' in unknown['quality_flags']
    filtered = walk(client,'metrics',limit=100,start='2000-01-01T00:00:00Z')
    assert len(filtered) == 26 and unknown not in filtered
    assert walk(client,'anomalies',limit=100,stream='metric',start='2000-01-01T00:00:00Z') == []
    for key in ('source_id','metric_name','entity'):
        assert walk(client,'metrics',limit=100,**{key:rows[0][key]}) == rows
        assert walk(client,'metrics',limit=100,**{key:'unknown'}) == []


@pytest.mark.parametrize('path', ['/static/PROJECT_STATE.md','/static/..%2Fbackend%2Fapp.py','/api/w08/evidence/..%2Fprivate','/api/w08/evidence/https%3A%2F%2Fexample.org','/.phase2-evaluation-private/','/reports/phase2/ml_run_001/bgl_2k/freeze.json','/api/w08/logs/unknown'])
def test_unknown_private_paths_denied(client,path):
    response = client.get(path)
    assert response.status_code == 404
    assert 'Traceback' not in response.text and 'C:\\Users' not in response.text


def test_private_field_and_duplicate_key_rejected(tmp_path):
    payload = json.loads((REAL_EXPORTS/'anomalies.json').read_text())
    payload['items'][0]['label'] = 1
    path = tmp_path/'invalid.json'
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError):
        load_public(path)
    path.write_text('{"items":[],"items":[]}')
    with pytest.raises(ValueError):
        load_public(path)


@pytest.mark.parametrize('corruption', ['partial','timeout','duplicate_hits','duplicate_keys','missing_shards'])
def test_corruption_becomes_503_not_empty_success(corruption):
    doc = json.loads((REAL_EXPORTS/'anomalies.json').read_text())['items'][0]
    body = {'timed_out':False,'_shards':{'total':1,'successful':1,'failed':0},'hits':{'hits':[{'_source':doc}]}}
    if corruption == 'partial': body['_shards'] = {'total':2,'successful':1,'failed':1}
    if corruption == 'timeout': body['timed_out'] = True
    if corruption == 'duplicate_hits': body['hits']['hits'].append(copy.deepcopy(body['hits']['hits'][0]))
    if corruption == 'missing_shards': body.pop('_shards')
    wire = json.dumps(body).encode()
    if corruption == 'duplicate_keys': wire = wire.replace(b'"timed_out": false', b'"timed_out": false,"timed_out": false')
    class Response:
        def __enter__(self): return self
        def __exit__(self,*a): pass
        def read(self,size): return wire
    reader = PublicRealReader(OpenSearchWriter('https://localhost:9200',transport=lambda *a,**kw: Response()))
    with TestClient(create_app(query_client=reader)) as c:
        for route in ('/health','/anomalies','/anomalies/'+doc['unit_id'],'/api/w08/logs','/api/w08/metrics','/api/w08/anomalies'):
            response = c.get(route)
            assert response.status_code == 503
            assert 'items' not in response.json()


def test_legacy_lists_unchanged(client):
    rows = json.loads((REAL_EXPORTS/'anomalies.json').read_text())['items']
    for stream in ('log','metric'):
        assert client.get('/anomalies',params={'stream':stream}).json() == {'items':[r for r in rows if r['stream']==stream and r['flagged']][:20]}
    assert client.get('/api/w08/anomalies',params={'stream':'invalid'}).status_code == 422
