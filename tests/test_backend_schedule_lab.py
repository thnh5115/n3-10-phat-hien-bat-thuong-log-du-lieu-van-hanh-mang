"""Opt-in integration of registered development derivations, not ML evaluation."""
import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from poc.backend.app import create_app
from poc.backend.derived import Derivations, POC
from poc.backend.w08_point_rule import load_run


def client(tmp_path, **kw):
    return TestClient(create_app(schedule_local=True, schedule_lab=True,
                                 schedule_state_root=tmp_path, **kw))


@pytest.mark.parametrize('dataset,count', [('registered',26),('controls',6),('lab',4)])
def test_bound_derivations_and_reference_immutability(tmp_path, dataset, count):
    before = {p:hashlib.sha256(p.read_bytes()).hexdigest() for p in
              [POC/'fixtures/w08/logs.jsonl',POC/'fixtures/w08/metrics.jsonl']}
    with client(tmp_path, point_rule_controls=True) as c:
        cap=c.get('/api/schedule/v1/capabilities').json()
        identity=cap['derived_identity'][dataset]
        for kind in ('templates','groups','related'):
            response=c.get(f'/api/schedule/v1/{kind}?dataset={dataset}')
            assert response.status_code==200
            body=response.json()
            assert all(body[k]==v for k,v in identity.items())
            assert body['dataset']==dataset
            assert body['data_mode']==('PUBLIC_SYNTHETIC' if dataset=='lab' else 'SYNTHETIC')
            if kind=='templates': assert len(body['items'])==count
            if kind=='related' and dataset!='lab':
                assert body['related']==[] and body['reason']=='mapping-unavailable'
        assert c.get('/static/schedule.js').status_code==200
        assert c.get('/schedule').status_code==200
    assert all(hashlib.sha256(p.read_bytes()).hexdigest()==h for p,h in before.items())


def test_groups_preserve_exact_detector_ids_without_extra_flags(tmp_path):
    with client(tmp_path, point_rule_controls=True) as c:
        assert c.get('/api/schedule/v1/groups').json()['items']==[]
        body=c.get('/api/schedule/v1/groups?dataset=controls').json()
        members=[m for group in body['items'] for m in group['member_detection_ids']]
        assert len(members)==4 and len(set(members))==4
        omitted=body['ungrouped']
        assert len(omitted)==1 and omitted[0]['reason']=='unknown-timezone'
        assert set(members+[r['detection_id'] for r in omitted])=={row['unit_id'] for row in load_run('controls')['items']}
        assert len(body['items'])==2


def test_generator_import_order_remains_callable():
    import poc.lab.cli
    from poc.lab import generate
    assert callable(generate) and len(generate(17)['logs'])==4


def test_registered_mapping_required_and_lab_evidence_resolves(tmp_path):
    with client(tmp_path) as c:
        links=c.get('/api/schedule/v1/related?dataset=lab').json()
        assert len(links['related'])==4 and links['reason'] is None
        for link in links['related']:
            assert link['run_id']==links['run_id']
            for ref in link['evidence_refs']:
                response=c.get('/api/schedule/v1/lab/records/'+ref)
                assert response.status_code==200
                row=response.json()
                assert row['record_id']==ref and row['run_id']==links['run_id']
                assert row['provenance']=='PUBLIC_SYNTHETIC'
                assert not {'truth','label','labels','expected_pairs','split'} & set(row)
        assert c.get('/api/schedule/v1/lab/records/unknown').status_code==404


def test_controls_disabled_and_invalid_dataset_fail_closed(tmp_path):
    with client(tmp_path) as c:
        assert 'controls' not in c.get('/api/schedule/v1/capabilities').json()['derived_identity']
        for kind in ('templates','groups','related'):
            assert c.get(f'/api/schedule/v1/{kind}?dataset=controls').status_code==403
            assert c.get(f'/api/schedule/v1/{kind}?dataset=private').status_code==422


def test_opt_in_required(tmp_path):
    with pytest.raises(ValueError): create_app(schedule_lab=True)
    with TestClient(create_app(schedule_local=True,schedule_state_root=tmp_path)) as c:
        assert c.get('/api/schedule/v1/templates').status_code==503
        assert c.get('/api/schedule/v1/lab/records/unknown').status_code==503


def test_tampered_mapping_registration_unavailable(monkeypatch):
    original=Path.read_text
    def changed(path,*a,**kw):
        value=original(path,*a,**kw)
        if path.name=='schedule_lab_registration.json':
            data=json.loads(value); data['mapping_digest']='0'*64
            return json.dumps(data)
        return value
    monkeypatch.setattr(Path,'read_text',changed)
    with pytest.raises(ValueError): Derivations().view('lab','related')


def test_count_change_without_registered_public_digest_rejected(monkeypatch):
    original=Path.read_text
    def changed(path,*a,**kw):
        value=original(path,*a,**kw)
        if path.name=='schedule_lab_registration.json':
            data=json.loads(value); data['count']=5
            return json.dumps(data)
        return value
    monkeypatch.setattr(Path,'read_text',changed)
    with pytest.raises(ValueError): Derivations().view('lab','related')


def test_live_unavailable_does_not_fall_back(tmp_path):
    class Failed:
        def read_fixture(self): raise OSError('offline')
    with client(tmp_path,w08_snapshot_reader=Failed()) as c:
        for path in ('capabilities','templates','groups','related'):
            assert c.get('/api/schedule/v1/'+path).status_code==503
        assert c.get('/api/schedule/v1/related?dataset=lab').status_code==200
