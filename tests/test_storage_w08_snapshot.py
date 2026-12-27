import copy
import pytest
from fastapi.testclient import TestClient
from poc.backend.app import create_app
from poc.storage.w08_snapshot import W08SnapshotReader
from poc.storage.opensearch import StorageError
from poc.ingestion.pipeline import ingest_file
from poc.ingestion.w08_fixture import ROOT, REGISTERED, load_fixture
import hashlib
import json


def reader(corruption=None):
    r = object.__new__(W08SnapshotReader)
    def request(method, path, body=None):
        stream = 'metric' if 'metrics' in path else 'log'
        name, source = REGISTERED[stream]
        docs = ingest_file(ROOT/name,stream=stream,source_id=source,source_kind='SYNTHETIC').records
        index = 'n310-'+stream+'s'
        digest = hashlib.sha256(json.dumps({d['record_id']:d for d in docs},sort_keys=True,allow_nan=False).encode()).hexdigest()
        if method == 'GET':
            return {index:{'mappings':{'_meta':{'owner':'n310-w08-local','sha256':digest}}}}
        hits = [{'_id':d['record_id'],'_index':index,'_source':copy.deepcopy(d)} for d in docs]
        payload = {'timed_out':False,'_shards':{'total':1,'successful':1,'failed':0},
                   'hits':{'total':{'value':len(hits),'relation':'eq'},'hits':hits}}
        if corruption == 'timeout':payload['timed_out']=True
        if corruption == 'shard':payload['_shards']['failed']=1
        if corruption == 'missing':hits.pop()
        if corruption == 'value':hits[0]['_source']['source_id']='foreign'
        if corruption == 'duplicate':hits[-1]=hits[0]
        if corruption == 'index':hits[0]['_index']='foreign'
        return payload
    r.request=request
    return r


def test_valid_snapshot_is_exact_registered_projection():
    assert reader().read_fixture()==load_fixture()


@pytest.mark.parametrize('bad',['timeout','shard','missing','value','duplicate','index'])
def test_bad_storage_never_falls_back(bad):
    r=reader(bad)
    with pytest.raises(StorageError):r.read_fixture()
    with TestClient(create_app(w08_snapshot_reader=r)) as c:
        for path in ['/health','/api/w08/logs','/api/w08/metrics','/api/w08/point-rule-v1/anomalies']:
            assert c.get(path).status_code==503


def test_api_live_snapshot_contract():
    with TestClient(create_app(w08_snapshot_reader=reader())) as c:
        for kind, total in [('logs',26),('metrics',27)]:
            p=c.get('/api/w08/'+kind+'?limit=100').json()
            assert p['storage_backend']=='OPENSEARCH' and p['total']==total
            row=p['items'][0]
            assert c.get('/api/w08/evidence/'+row['evidence_ref']).json()['record']==row
        assert c.get('/api/w08/point-rule-v1/anomalies').json()['total']==0
        assert c.get('/anomalies').json()['items']==[]
