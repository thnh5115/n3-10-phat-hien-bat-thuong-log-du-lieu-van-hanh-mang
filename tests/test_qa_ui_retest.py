"""Read-only existing-server retest. Never invoke original lifecycle fixture."""
import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from poc.backend.app import create_app
from poc.tests import test_phase2_qa_integration as original

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'poc/reports/phase2/qa_ui_retest_final_evidence'
# Preserve every original non-lifecycle assertion by reusing functions unchanged.
for name in dir(original):
    if name.startswith('test_') and name != 'test_restart_identical_file_state_without_storage':
        globals()[name] = getattr(original, name)

class Existing(original.Live):
    def __init__(self):
        self.base = 'http://127.0.0.1:18341'
        self.requests = []
    def start(self):
        raise AssertionError('No process lifecycle permission')
    def stop(self):
        raise AssertionError('No process lifecycle permission')

@pytest.fixture(scope='session')
def live():
    reader = Existing()
    yield reader
    (OUT / 'http.json').write_text(json.dumps({'requests': reader.requests, 'lifecycle': 'NOT RUN: existing server cleanup approval held; no start/stop/restart'}, indent=2), encoding='utf-8')

def test_synthetic_testclient_snapshot_both_streams():
    snapshots = {}
    with TestClient(create_app(ROOT / 'poc/ml/public/anomalies.json')) as client:
        for stream in ('log', 'metric'):
            response = client.get('/anomalies', params={'stream': stream, 'limit': 20})
            assert response.status_code == 200
            items = response.json()['items']
            assert items and all(d['stream'] == stream for d in items)
            for doc in items:
                detail = client.get('/anomalies/' + doc['unit_id'])
                assert detail.status_code == 200 and detail.json() == doc
            snapshots[stream] = {'list': response.json(), 'detail': items[0]}
    (OUT / 'synthetic_snapshot.json').write_text(json.dumps(snapshots, ensure_ascii=False, indent=2), encoding='utf-8')
