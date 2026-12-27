from fastapi.testclient import TestClient
from poc.backend.app import create_app
from poc.tools.demo_local import ready
import pytest


def test_independent_status_and_quality(tmp_path):
    class Down:
        def read_fixture(self):raise OSError('offline')
    with TestClient(create_app(schedule_local=True,schedule_lab=True,schedule_state_root=tmp_path,w08_snapshot_reader=Down())) as c:
        body=c.get('/api/schedule/v1/status').json()
        assert body['components']['registered']['status']=='unavailable'
        assert body['components']['lab']['status']=='ready'
        assert body['components']['controls']['status']=='disabled'
        assert len(body['quality'])==2
        assert {q['reasons'][0] for q in body['quality']}=={'timezone-unknown (replay quarantine)','missing-value (not scoreable)'}
        assert c.get('/api/schedule/v1/pipeline').status_code==503
        links=c.get('/api/schedule/v1/related?dataset=lab').json()['related']
        r=c.get('/api/schedule/v1/record/lab/'+links[0]['log_ref']).json()
        assert r['record']['record_id']==links[0]['log_ref']
        assert c.get('/api/schedule/v1/record/controls/id').status_code==403
        assert c.get('/api/schedule/v1/record/lab/unknown').status_code==404


def test_readiness_retries_and_deadline():
    now=[0];calls=[]
    def sleep(n):now[0]+=n
    def check():
        calls.append(1)
        if len(calls)<3:raise OSError('initializing')
    ready(check,2,clock=lambda:now[0],sleep=sleep)
    assert len(calls)==3
    with pytest.raises(RuntimeError):ready(lambda:(_ for _ in ()).throw(OSError()),1,clock=lambda:now[0],sleep=sleep)
