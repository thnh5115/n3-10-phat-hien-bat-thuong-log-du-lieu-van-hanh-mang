"""Independent QA against actual ML export; no owner-source writes."""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from poc.backend.app import load_public, create_app

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / 'poc/ml/public/anomalies.json'


def test_actual_export_exact_coverage_and_unavailable_metadata():
    producer = json.loads(PUBLIC.read_text(encoding='utf-8'))['items']
    docs = load_public(PUBLIC)
    assert len(producer) == len(docs) == 24
    with TestClient(create_app(PUBLIC)) as client:
        for stream in ('log', 'metric'):
            expected = {d['unit_id'] for d in producer if d['stream'] == stream and d['flagged']}
            actual = client.get('/anomalies', params={'stream': stream, 'limit': 100}).json()['items']
            assert {d['unit_id'] for d in actual} == expected
            for doc in actual:
                assert client.get('/anomalies/' + doc['unit_id']).json() == doc
                assert doc['window']['end'] is None
                assert doc['components']['iforest']['model_version'] is None
                assert doc['components']['rule']['rule_version'] is None
                assert doc['provenance']['locator'] == 'unavailable'
        for doc in producer:
            if not doc['flagged']:
                assert client.get('/anomalies/' + doc['unit_id']).status_code == 404


@pytest.mark.parametrize('mutation', ['truth', 'nested_private', 'nan', 'duplicate', 'boolean_score', 'bad_comparator', 'unknown_envelope', 'oversize'])
def test_export_fail_closed(tmp_path, mutation):
    payload = json.loads(PUBLIC.read_text(encoding='utf-8'))
    doc = payload['items'][0]
    if mutation == 'truth': doc['truth'] = 'QA_PRIVATE_SENTINEL'
    elif mutation == 'nested_private': doc['components']['rule']['labels'] = [1]
    elif mutation == 'nan': doc['components']['iforest']['score'] = float('nan')
    elif mutation == 'duplicate': payload['items'].append(copy.deepcopy(doc))
    elif mutation == 'boolean_score': doc['components']['iforest']['score'] = True
    elif mutation == 'bad_comparator': doc['components']['iforest']['comparator'] = '>='
    elif mutation == 'unknown_envelope': payload['private_path'] = 'QA_PRIVATE_SENTINEL'
    path = tmp_path / 'invalid.json'
    path.write_text(' ' * 2_000_001 if mutation == 'oversize' else json.dumps(payload), encoding='utf-8')
    with pytest.raises(ValueError): load_public(path)


def test_serving_import_isolation():
    command = [sys.executable, '-c', "import sys; import poc.backend.app; assert not any(k.startswith(('poc.ml', 'sklearn', 'numpy')) for k in sys.modules)"]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('args', [['--host','0.0.0.0'], ['--host','192.168.1.1'], ['--port','0'], ['--port','65536'], ['--public-artifact', str(ROOT / 'poc/reports/ml_synthetic.json')]])
def test_cli_rejects_unsafe_arguments(args):
    result = subprocess.run([sys.executable, '-m', 'poc.backend.app', *args], cwd=ROOT, capture_output=True, text=True, timeout=15)
    assert result.returncode == 2
    assert 'Traceback' not in result.stderr
