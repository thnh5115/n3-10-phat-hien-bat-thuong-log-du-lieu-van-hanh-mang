"""Independent N310 QA: real pinned input, separate controls, copied negatives only."""
import copy
import hashlib
import json
import math
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from poc.backend.app import create_app
from poc.backend import w08_point_rule as be
from poc.ml import w08_point_rule as ml
from poc.ingestion.pipeline import ingest_file
from poc.ingestion.w08_fixture import load_fixture

ROOT = Path(__file__).resolve().parents[2]
API = '/api/w08/point-rule-v1'
LEDGER_KEYS = set('stream source_id record_id unit_id evidence_ref event_time source_time timezone_status quality_flags status reason flagged rule_component'.split())
PUBLIC_KEYS = set('unit_id stream source_id record_id event_time source_time timezone_status quality_flags unit_kind method evidence_refs rule_component'.split())

def sha(b):
    return hashlib.sha256(b).hexdigest()

def canon(v):
    return json.dumps(v, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()

def read(p):
    return json.loads(p.read_bytes())

def inputs(dataset):
    if dataset == 'registered':
        return {k: v for k, v in load_fixture().items() if k in ('log', 'metric')}
    rows = {}
    for stream in ('log', 'metric'):
        path = ROOT / 'poc/fixtures/w08_point_controls' / (stream + 's.jsonl')
        raw = [json.loads(line) for line in path.read_bytes().splitlines()]
        batch = ingest_file(path, stream=stream, source_id='w08-control-' + stream, source_kind='SYNTHETIC', max_bytes=100000, max_rows=100)
        assert batch.counts['quarantined'] == 0
        rows[stream] = []
        for original, n in zip(raw, batch.records, strict=True):
            r = {k: n[k] for k in ('record_id','source_id','event_time','quality_flags')}
            r['source_time'] = original['timestamp'] if n['event_time'] is None else None
            if stream == 'log':
                r.update(severity=n['severity'], message_redacted=n['message_redacted'])
            else:
                r.update(metric_name=n['metric_name'], entity=n['service'], value=n['value'], unit=n['unit'])
            r['evidence_ref'] = 'w08-' + n['record_id']
            rows[stream].append(r)
    return rows

def runpath(dataset):
    return be.RUN_ROOT / dataset / be.RUNS[dataset][0]

def expected_flag(stream, row):
    v = row['severity'] if stream == 'log' else row['value']
    if stream == 'log':
        return None if v not in ('INFO','WARN','ERROR','CRITICAL') else v in ('ERROR','CRITICAL')
    assert v is None or (type(v) in (int,float) and math.isfinite(v))
    return None if v is None else v >= 100.0

@pytest.mark.parametrize('index', range(53))
def test_registered_each_source_identity_status_and_schema(index):
    src = inputs('registered')
    ordered = [(s,r) for s in ('log','metric') for r in src[s]]
    stream, row = ordered[index]
    ledger = read(runpath('registered')/'status_ledger.json')['rows']
    assert len(ledger) == 53
    actual = ledger[index]
    assert set(actual) == LEDGER_KEYS
    for key in ('record_id','source_id','event_time','source_time','quality_flags','evidence_ref'):
        assert actual[key] == row[key]
    assert actual['unit_id'] == f"w08-point-v1:{stream}:{row['record_id']}"
    assert actual['stream'] == stream
    assert actual['timezone_status'] == ('unknown' if row['event_time'] is None else 'explicit')
    flag = expected_flag(stream, row)
    assert actual['flagged'] is flag
    if flag is None:
        assert actual['status'] == 'not_scoreable' and actual['reason'] == 'missing-value'
        assert actual['rule_component'] is None
    else:
        assert actual['status'] == 'scored' and actual['reason'] is None
        c = actual['rule_component']
        assert set(c) == {'method','feature','comparator','threshold','observed','flagged'}
        assert c['method'] == 'rule_only' and c['flagged'] is flag
        assert c['observed'] == row['severity' if stream == 'log' else 'value']
        assert c['feature'] == ('severity' if stream == 'log' else 'value')
        assert c['comparator'] == ('in' if stream == 'log' else '>=')
        assert c['threshold'] == (['ERROR','CRITICAL'] if stream == 'log' else 100.0)

@pytest.mark.parametrize('dataset,total,scored,nots,flags', [('registered',53,52,1,0),('controls',11,8,3,5)])
def test_real_producer_consumer_identity_bijection(dataset,total,scored,nots,flags):
    rows = inputs(dataset)
    config = ROOT/'poc/contracts'/('w08-point-rule-config.json' if dataset == 'registered' else 'w08-point-rule-controls-config.json')
    normalized = sha(canon(rows))
    runid = sha(canon({'config_sha256':sha(config.read_bytes()),'normalized_sha256':normalized,'recipe_id':be.RECIPE,'contract_version':be.CONTRACT}))
    path = runpath(dataset)
    before = {p.name:sha(p.read_bytes()) for p in path.iterdir()}
    assert ml.produce(control=dataset == 'controls') == path
    assert before == {p.name:sha(p.read_bytes()) for p in path.iterdir()}
    m,l,p = [read(path/n) for n in ('manifest.json','status_ledger.json','public_projection.json')]
    assert m['run_id'] == l['run_id'] == p['run_id'] == runid
    assert m['scorer_source_sha256'] == sha((ROOT/'poc/ml/w08_point_rule.py').read_bytes())
    assert m['adapter_source_sha256'] is None
    for n,k in [('status_ledger.json','ledger_sha256'),('public_projection.json','public_sha256')]:
        assert m[k] == sha((path/n).read_bytes())
    assert m['counts']['total'] == dict(input=total,scored=scored,not_scoreable=nots,flagged=flags)
    expected = [(s,r) for s in ('log','metric') for r in rows[s]]
    assert len(l['rows']) == total and len({r['record_id'] for r in l['rows']}) == total
    positives=[]
    for actual,(s,r) in zip(l['rows'], expected, strict=True):
        assert set(actual) == LEDGER_KEYS
        assert actual['record_id'] == r['record_id'] and actual['source_id'] == r['source_id']
        flag=expected_flag(s,r)
        assert actual['flagged'] is flag
        assert actual['status'] == ('not_scoreable' if flag is None else 'scored')
        if flag: positives.append(actual)
    assert len(positives) == len(p['items']) == flags
    for a,b in zip(positives,p['items'],strict=True):
        assert set(b) == PUBLIC_KEYS
        assert b['unit_id'] == a['unit_id'] and b['evidence_refs'] == [a['evidence_ref']]
        assert b['rule_component'] == {k:v for k,v in a['rule_component'].items() if k != 'observed'}
    assert be.load_run(dataset)['counts'] == m['counts']

@pytest.mark.parametrize('value',[True,False,'100',float('nan'),float('inf'),float('-inf')])
def test_producer_invalid_numeric_semantics(value):
    rows=inputs('registered'); rows['metric'][0]['value']=value
    with pytest.raises(ValueError): ml.validate_rows(rows,expected_digest=None)

@pytest.mark.parametrize('field,value',[('metric_name','other'),('unit','ms'),('source_id','foreign'),('evidence_ref','../x'),('event_time',None),('quality_flags',['timestamp-without-timezone'])])
def test_producer_reject_invalid_row(field,value):
    rows=inputs('registered'); rows['metric'][0][field]=value
    with pytest.raises(ValueError): ml.validate_rows(rows,expected_digest=None)

@pytest.mark.parametrize('severity',[True,1,{},[]])
def test_producer_nonstring_severity_rejected(severity):
    rows=inputs('registered');rows['log'][0]['severity']=severity
    with pytest.raises(ValueError): ml.validate_rows(rows,expected_digest=None)

@pytest.mark.parametrize('blob',[b'{"a":1,"a":2}',b'{"a":NaN}',b'{"a":Infinity}',b'{"a":-Infinity}'])
def test_strict_json_both_sides(blob):
    for parser in (ml.strict_json,be._json):
        with pytest.raises(ValueError): parser(blob)

@pytest.mark.parametrize('mutation',['missing','extra','reorder','duplicate','ref','flag_int','observed_bool','status','count_bool','public_missing','public_duplicate','public_extra','public_ref','config','scorer','loader','normalizer','runid','label','time','partial','duplicate_json','nonfinite'])
def test_consumer_rejects_self_rehashed_copies(tmp_path,mutation):
    dataset='controls'; target=tmp_path/dataset/be.RUNS[dataset][0]
    shutil.copytree(runpath(dataset),target)
    m,l,p=[read(target/n) for n in ('manifest.json','status_ledger.json','public_projection.json')]
    r=l['rows'][0]
    if mutation=='missing': l['rows'].pop()
    elif mutation=='extra': l['rows'].append(copy.deepcopy(r))
    elif mutation=='reorder': l['rows'].reverse()
    elif mutation=='duplicate': l['rows'][1]=copy.deepcopy(r)
    elif mutation=='ref': r['evidence_ref']='../foreign'
    elif mutation=='flag_int': r['flagged']=int(r['flagged'])
    elif mutation=='observed_bool': r['rule_component']['observed']=True
    elif mutation=='status': r['status']='not_scoreable'
    elif mutation=='count_bool': m['counts']['log']['flagged']=True
    elif mutation=='public_missing': p['items'].pop()
    elif mutation=='public_duplicate': p['items'].append(copy.deepcopy(p['items'][0]))
    elif mutation=='public_extra': p['items'][0]['label']='secret'
    elif mutation=='public_ref': p['items'][0]['evidence_refs']=['w08-foreign']
    elif mutation=='config': m['config_sha256']='0'*64
    elif mutation in ('scorer','loader','normalizer'): m[mutation+'_source_sha256']='0'*64
    elif mutation=='runid': m['run_id']='0'*64
    elif mutation=='label': r['label']=True
    elif mutation=='time': r['source_time']='2026-01-01T00:00:00'
    elif mutation=='partial': (target/'public_projection.json').unlink()
    elif mutation=='duplicate_json':
        (target/'manifest.json').write_bytes(b'{"x":1,"x":2}')
        with pytest.raises(ValueError): be.load_run(dataset,run_root=tmp_path)
        return
    elif mutation=='nonfinite': r['rule_component']['observed']=float('inf')
    if mutation!='partial':
        for n,obj in [('status_ledger.json',l),('public_projection.json',p)]:
            blob=(json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()+b'\n')
            (target/n).write_bytes(blob)
            m['ledger_sha256' if n.startswith('status') else 'public_sha256']=sha(blob)
        (target/'manifest.json').write_bytes(canon(m)+b'\n')
    with pytest.raises(ValueError): be.load_run(dataset,run_root=tmp_path)

def test_default_controls_forbidden_and_static_current():
    with TestClient(create_app()) as c:
        assert c.get(API+'/anomalies?dataset=controls').status_code==403
        r=c.get('/static/point-rule.js')
        assert r.status_code==200 and r.content==(ROOT/'poc/frontend/point-rule.js').read_bytes()
        assert 'javascript' in r.headers['content-type']

@pytest.mark.parametrize('suffix,code', [('?stream=bad',422),('?limit=0',422),('?dataset=bad',422),('?source_id=foreign',400),('?start=2026-01-01T00:00:00',400),('?cursor=bad',400),('/unknown',404)])
def test_api_negative(suffix,code):
    with TestClient(create_app(point_rule_controls=True)) as c:
        assert c.get(API+'/anomalies'+suffix).status_code==code

@pytest.mark.parametrize('dataset,stream,total',[('registered','log',0),('registered','metric',0),('controls','log',2),('controls','metric',3)])
def test_api_same_run_pagination_detail_evidence(dataset,stream,total):
    with TestClient(create_app(point_rule_controls=True)) as c:
        items=[];cursor=None
        while True:
            params=dict(dataset=dataset,stream=stream,limit=1)
            if cursor: params['cursor']=cursor
            response=c.get(API+'/anomalies',params=params);assert response.status_code==200
            data=response.json();assert data['coverage_verified'] is True and data['run_id']==be.RUNS[dataset][0]
            assert data['total']==total
            items.extend(data['items']);cursor=data['next_cursor']
            if not data['has_more']:break
        assert len(items)==total and len({i['unit_id'] for i in items})==total
        for item in items:
            d=c.get(API+'/anomalies/'+item['unit_id'],params={'dataset':dataset});assert d.status_code==200
            assert d.json()==item
            e=c.get(API+'/evidence/'+item['evidence_refs'][0],params={'dataset':dataset});assert e.status_code==200
            ev=e.json();assert ev['run_id']==data['run_id'] and ev['record']['record_id']==item['record_id']
            assert ev['record']['source_id']==item['source_id']

def test_private_ledger_routes_absent():
    with TestClient(create_app(point_rule_controls=True)) as c:
        for path in ('/status','/ledger','/manifest','/status_ledger.json','/private','/coverage'):
            assert c.get(API+path).status_code==404

def test_consumer_source_pins_current_not_payload_imports():
    assert sha((ROOT/'poc/backend/w08_point_rule.py').read_bytes())=='620680d7510ff786c61b0d36a6ab50446ef17cb635dfc73189497b63a4958424'
    for name,digest in be.SOURCE_HASHES.items(): assert sha((ROOT/name).read_bytes())==digest
    for dataset in ('registered','controls'):
        assert sha((runpath(dataset)/'manifest.json').read_bytes())==be.RUNS[dataset][1]
    # Review corroboration: only static trusted imports, no runtime import/eval from payload.
    import ast
    for path in ('poc/backend/w08_point_rule.py','poc/ml/w08_point_rule.py'):
        tree=ast.parse((ROOT/path).read_text(encoding='utf-8'))
        assert not [n for n in ast.walk(tree) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id in ('eval','exec','__import__')]


def isolated_producer(tmp_path, monkeypatch):
    # Only relocate trusted fixed files to QA-owned temp; never mutate published owner run.
    for name in ('poc/contracts/w08-point-rule-config.json','poc/contracts/w08-point-rule-controls-config.json','poc/contracts/w08-point-rule-schema.json','poc/ingestion/pipeline.py','poc/ingestion/w08_fixture.py','poc/fixtures/w08/logs.jsonl','poc/fixtures/w08/metrics.jsonl'):
        dest=tmp_path/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,dest)
    monkeypatch.setattr(ml,'ROOT',tmp_path)
    monkeypatch.setattr(ml,'CONFIG',tmp_path/'poc/contracts/w08-point-rule-config.json')
    monkeypatch.setattr(ml,'CONTROL_CONFIG',tmp_path/'poc/contracts/w08-point-rule-controls-config.json')
    monkeypatch.setattr(ml,'SCHEMA',tmp_path/'poc/contracts/w08-point-rule-schema.json')
    return tmp_path/'poc/reports/w08/point_rule/runs/registered'


def test_real_publication_into_isolated_qa_root(tmp_path,monkeypatch):
    parent=isolated_producer(tmp_path,monkeypatch)
    path=ml.produce()
    assert path.parent==parent
    for p in runpath('registered').iterdir():assert (path/p.name).read_bytes()==p.read_bytes()
    assert ml.produce()==path
    assert not list(parent.glob('.staging-*'))


@pytest.mark.parametrize('damage',['missing','extra','changed'])
def test_producer_collision_never_overwrites_qa_copy(tmp_path,monkeypatch,damage):
    parent=isolated_producer(tmp_path,monkeypatch)
    target=parent/be.RUNS['registered'][0];shutil.copytree(runpath('registered'),target)
    if damage=='missing':(target/'manifest.json').unlink()
    if damage=='extra':(target/'extra.txt').write_text('QA negative',encoding='utf-8')
    if damage=='changed':(target/'status_ledger.json').write_text('{}',encoding='utf-8')
    before={p.name:p.read_bytes() for p in target.iterdir()}
    with pytest.raises(ValueError,match='collision'):ml.produce()
    assert before=={p.name:p.read_bytes() for p in target.iterdir()}


def test_producer_staging_failure_cleanup_no_publish(tmp_path,monkeypatch):
    parent=isolated_producer(tmp_path,monkeypatch)
    def fail(_):raise OSError('QA injected write failure')
    monkeypatch.setattr(ml.os,'fsync',fail)
    with pytest.raises(OSError):ml.produce()
    assert not (parent/be.RUNS['registered'][0]).exists()
    assert list(parent.iterdir())==[]


@pytest.mark.parametrize('drift',['config','schema','raw','loader','normalizer'])
def test_producer_identity_drift_before_publish(tmp_path,monkeypatch,drift):
    parent=isolated_producer(tmp_path,monkeypatch)
    paths={'config':ml.CONFIG,'schema':ml.SCHEMA,'raw':tmp_path/'poc/fixtures/w08/logs.jsonl','loader':tmp_path/'poc/ingestion/w08_fixture.py','normalizer':tmp_path/'poc/ingestion/pipeline.py'}
    p=paths[drift];p.write_bytes(p.read_bytes()+b'\n')
    with pytest.raises(ValueError):ml.produce()
    assert not parent.exists()


def test_api_unavailable_not_empty_success(monkeypatch):
    def reject(_):raise ValueError('QA injected validation failure')
    monkeypatch.setattr(be,'load_run',reject)
    with TestClient(create_app()) as c:
        r=c.get(API+'/anomalies')
        assert r.status_code==503 and r.json()=={'detail':'Point-rule source unavailable'}
