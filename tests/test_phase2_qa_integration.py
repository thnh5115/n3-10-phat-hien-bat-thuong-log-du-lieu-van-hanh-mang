"""Independent live loopback PUBLIC_REAL tests; no evaluator, labels or OpenSearch."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'poc/reports/phase2'
ARTIFACT = ROOT / 'poc/public/phase2/anomalies.json'
PIN = '1a76f913e30d471416fda977d45d3f8177d06f9a581b2b643cd4e743a5cadd27'
DOCS = json.loads(ARTIFACT.read_text(encoding='utf-8'))['items']
FORBIDDEN = {'label', 'labels', 'truth', 'ground_truth', 'message', 'message_redacted', 'raw', 'raw_message', 'evaluation', 'y_true', 'target'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def keys(value):
    if isinstance(value, dict):
        for key, child in value.items():
            yield key.lower()
            yield from keys(child)
    elif isinstance(value, list):
        for child in value:
            yield from keys(child)


class Live:
    def __init__(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            self.port = sock.getsockname()[1]
        self.base = f'http://127.0.0.1:{self.port}'
        self.requests = []
        self.lifecycle = []
        self.proc = None
        self.handle = None

    def request(self, path, method='GET'):
        request = urllib.request.Request(self.base + path, method=method)
        try:
            response = urllib.request.urlopen(request, timeout=10)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            body = response.read()
            status = response.status
        self.requests.append({'path': path, 'method': method, 'status': status, 'sha256': sha(body)})
        assert b'Traceback' not in body and b'C:\\Users' not in body
        try:
            payload = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            payload = None
        if payload is not None:
            assert not (set(keys(payload)) & FORBIDDEN)
        return status, payload, body

    def start(self):
        log = OUT / f'qa_integration_server_{len(self.lifecycle)}.log'
        self.handle = log.open('wb')
        command = [sys.executable, '-m', 'poc.backend.app', '--host', '127.0.0.1', '--port', str(self.port), '--public-artifact', str(ARTIFACT)]
        self.proc = subprocess.Popen(command, cwd=ROOT, stdout=self.handle, stderr=subprocess.STDOUT)
        self.lifecycle.append({'event': 'start', 'command': command, 'pid': self.proc.pid, 'port': self.port, 'log': str(log.relative_to(ROOT))})
        for _ in range(100):
            assert self.proc.poll() is None, 'backend exited before readiness'
            try:
                status, payload, _ = self.request('/health')
                if status == 200:
                    return
            except OSError:
                time.sleep(0.1)
        raise AssertionError('readiness timed out')

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            # Windows venv python is a redirector: stop the owned process tree,
            # not only the launcher. This is crash/restart, not graceful shutdown.
            killer = subprocess.run(['taskkill', '/PID', str(self.proc.pid), '/T', '/F'], capture_output=True, text=True)
            code = self.proc.wait(timeout=15)
            self.lifecycle.append({'event': 'forced_tree_terminate_NOT_graceful', 'pid': self.proc.pid, 'exit_code': code, 'taskkill_exit_code': killer.returncode, 'taskkill_output': killer.stdout + killer.stderr})
            assert killer.returncode == 0
            for _ in range(100):
                with socket.socket() as sock:
                    if sock.connect_ex(('127.0.0.1', self.port)) != 0:
                        break
                time.sleep(0.05)
            else:
                raise AssertionError('owned backend socket remained active after tree termination')
        if self.handle:
            self.handle.close()
        self.proc = None


@pytest.fixture(scope='session')
def live():
    server = Live()
    try:
        server.start()
        yield server
    finally:
        server.stop()
        (OUT / 'qa_integration_http.json').write_text(json.dumps({'requests': server.requests, 'request_count': len(server.requests), 'lifecycle': server.lifecycle, 'artifact_sha256_after': sha(ARTIFACT.read_bytes()), 'opensearch': 'BLOCKED_APPROVAL_HELD_NOT_CONTACTED'}, indent=2), encoding='utf-8')


def test_exact_artifact_identity_and_unique_counts():
    assert sha(ARTIFACT.read_bytes()) == PIN
    assert len(DOCS) == len({d['unit_id'] for d in DOCS}) == 208
    assert sum(d['stream'] == 'log' for d in DOCS) == 172
    assert sum(d['stream'] == 'metric' for d in DOCS) == 36
    assert all(d['flagged'] and d['data_kind'] == 'PUBLIC_REAL' for d in DOCS)
    assert not (set(keys(DOCS)) & FORBIDDEN)


def test_health_is_file_not_storage(live):
    assert live.request('/health')[:2] == (200, {'status': 'ok', 'mode': 'public-real-file', 'data_mode': 'PUBLIC_REAL'})


@pytest.mark.parametrize('stream', ['log', 'metric', None])
def test_exact_lists_and_limit(live, stream):
    suffix = '&stream=' + stream if stream else ''
    expected = [d for d in DOCS if stream is None or d['stream'] == stream]
    for limit in (1, 20, 100):
        status, payload, _ = live.request('/anomalies?limit=' + str(limit) + suffix)
        assert status == 200 and payload == {'items': expected[:limit]}


@pytest.mark.parametrize('doc', DOCS, ids=[d['unit_id'] for d in DOCS])
def test_every_actual_detail(live, doc):
    status, payload, _ = live.request('/anomalies/' + doc['unit_id'])
    assert status == 200 and payload == doc
    assert set(payload['components']) == {'baseline', 'iforest'}
    assert all(c['comparator'] == '>' and c['flagged'] == (c['score'] > c['threshold']) for c in payload['components'].values())
    if doc['stream'] == 'metric':
        assert payload['event_time'] is None
        assert payload['provenance']['quality_flags'] == ['timestamp-without-timezone', 'unit-unknown']


@pytest.mark.parametrize('query', ['limit=0', 'limit=101', 'limit=-1', 'limit=x', 'limit=1.5', 'stream=all', 'stream=', 'stream=LOG', 'stream=%3Cscript%3E'])
def test_invalid_queries_are_422(live, query):
    assert live.request('/anomalies?' + query)[0] == 422


@pytest.mark.parametrize('path', ['/docs', '/redoc', '/openapi.json', '/labels', '/truth', '/evaluation', '/datasets/bgl/BGL_2k.log', '/poc/datasets/bgl/BGL_2k.log', '/datasets/nab/realTraffic/speed_7578.csv', '/public/phase2/anomalies.json', '/poc/public/phase2/anomalies.json', '/static/../data_registry/registry.json', '/static/%2e%2e%2fdatasets%2fbgl%2fBGL_2k.log', '/static/registry.json', '/anomalies/not-found', '/anomalies/%3Cscript%3E'])
def test_private_raw_docs_and_missing_routes_closed(live, path):
    status, payload, _ = live.request(path)
    assert status == 404 and payload == {'detail': 'Not found'} or status == 404 and payload == {'detail': 'Not Found'}


@pytest.mark.parametrize('method', ['POST', 'PUT', 'DELETE', 'PATCH'])
def test_read_only(live, method):
    assert live.request('/anomalies', method)[0] == 405


def test_static_allowlist_and_no_evaluator_import(live):
    for path in ['/', '/static/app.js', '/static/styles.css']:
        assert live.request(path)[0] == 200
    source = (ROOT / 'poc/backend/app.py').read_text(encoding='utf-8')
    assert 'import evaluator' not in source


def test_restart_identical_file_state_without_storage(live):
    before = {d['unit_id']: sha(live.request('/anomalies/' + d['unit_id'])[2]) for d in DOCS}
    live.stop()
    with socket.socket() as sock:
        assert sock.connect_ex(('127.0.0.1', live.port)) != 0
    live.start()
    assert live.request('/health')[1]['mode'] == 'public-real-file'
    after = {d['unit_id']: sha(live.request('/anomalies/' + d['unit_id'])[2]) for d in DOCS}
    assert before == after
    assert sha(ARTIFACT.read_bytes()) == PIN
