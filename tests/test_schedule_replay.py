"""Operator-owned replay verification; no external store or historical artifacts."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess
import sys
import sqlite3

import pytest
from fastapi.testclient import TestClient

from poc.backend.schedule import ReplayStore, ReplaySpec, ReplayConflict, state_root
from poc.backend.app import create_app
from poc.ingestion.replay import run_worker


def test_snapshot_is_real_and_idempotent(tmp_path):
    store = ReplayStore(tmp_path)
    spec = ReplaySpec(snapshot_id='w08-synthetic-v1', idempotency_key='example', speed=10)
    job, fresh = store.create(spec)
    assert fresh is True
    assert job['counts']['input'] == 53
    assert job['config_version'] == 'schedule-replay-v1'
    assert job['counts']['acked'] == 0
    assert job['counts']['remaining'] == 53
    assert store.create(spec) == (job, False)
    with pytest.raises(ReplayConflict):
        store.create(ReplaySpec(snapshot_id='w08-synthetic-v1', idempotency_key='example', speed=2))
    with pytest.raises(ValueError):
        store.create(ReplaySpec(snapshot_id='other', idempotency_key='example2', speed=1))


def test_reopen_pause_resume_complete_and_terminal(tmp_path):
    store = ReplayStore(tmp_path)
    job, _ = store.create(ReplaySpec('w08-synthetic-v1', 'restart', 1000))
    job_id = job['job_id']
    assert store.action(job_id, 'start')['state'] == 'running'
    assert store.step(job_id, 1)['counts']['acked'] == 1
    assert store.action(job_id, 'pause')['state'] == 'paused'
    with pytest.raises(ReplayConflict):
        store.step(job_id, 1)
    store = ReplayStore(tmp_path)
    assert store.get(job_id)['counts']['acked'] == 1
    assert store.action(job_id, 'resume')['state'] == 'running'
    end = store.step(job_id, 100)
    assert end['state'] == 'completed'
    assert end['counts'] == {'input': 53, 'acked': 52, 'quarantined': 1, 'remaining': 0}
    assert store.sink_count(job_id) == 52
    assert store.quarantined(job_id) == [{'record_id': store.quarantined(job_id)[0]['record_id'],
                                           'reason': 'timezone-unknown'}]
    with sqlite3.connect(store.db) as db:
        rows = [json.loads(row[0]) for row in db.execute('SELECT payload FROM sink WHERE job_id=?', (job_id,))]
        all_rows = [json.loads(row[0]) for row in db.execute('SELECT payload FROM rows WHERE job_id=?', (job_id,))]
    assert len({row['record_id'] for row in rows}) == 52
    assert all(row['event_time'] is not None for row in rows)
    missing = [row for row in all_rows if row['source_id'] == 'w08-metric' and row['value'] is None]
    assert len(missing) == 1
    assert missing[0]['quality_flags'] == ['missing-value']
    assert [row for row in rows if row['record_id'] == missing[0]['record_id']] == missing
    with pytest.raises(ReplayConflict):
        store.action(job_id, 'start')


def test_failure_rolls_back_and_recovery_keeps_checkpoint(tmp_path):
    store = ReplayStore(tmp_path)
    job, _ = store.create(ReplaySpec('w08-synthetic-v1', 'failure', 1))
    job_id = job['job_id']
    store.action(job_id, 'start')
    def reject(_):
        raise RuntimeError('sink refused')
    with pytest.raises(RuntimeError):
        store.step(job_id, 3, acknowledge=reject)
    store = ReplayStore(tmp_path)
    assert store.get(job_id)['counts']['acked'] == 0
    assert store.sink_count(job_id) == 0
    assert store.get(job_id)['state'] == 'partial_failed'
    store.action(job_id, 'resume')
    assert store.step(job_id, 2)['counts']['acked'] == 2
    assert store.action(job_id, 'cancel')['state'] == 'cancelled'
    assert store.get(job_id)['counts']['remaining'] == 51


def test_two_connections_serialize_without_duplicate_sink(tmp_path):
    a, b = ReplayStore(tmp_path), ReplayStore(tmp_path)
    job, _ = a.create(ReplaySpec('w08-synthetic-v1', 'race', 1))
    job_id = job['job_id']
    a.action(job_id, 'start')
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda store: store.step(job_id, 10), (a, b)))
    assert sorted(row['counts']['acked'] for row in results) == [10, 20]
    assert a.sink_count(job_id) == 20


def test_two_connections_create_same_identity_once(tmp_path):
    stores = (ReplayStore(tmp_path), ReplayStore(tmp_path))
    spec = ReplaySpec('w08-synthetic-v1', 'simultaneous', 1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda store: store.create(spec), stores))
    assert sorted(fresh for _, fresh in results) == [False, True]
    assert results[0][0]['job_id'] == results[1][0]['job_id']
    assert len(stores[0].list()) == 1


def test_replay_speed_affects_delay_without_changing_event_time(tmp_path):
    store = ReplayStore(tmp_path)
    slow, _ = store.create(ReplaySpec('w08-synthetic-v1', 'slow', 1))
    fast, _ = store.create(ReplaySpec('w08-synthetic-v1', 'fast', 1000))
    for job in (slow, fast):
        store.action(job['job_id'], 'start')
        store.step(job['job_id'], 1)
    assert store.next_delay(slow['job_id']) == 60.0
    assert store.next_delay(fast['job_id']) == 0.06


def test_opt_in_api_contract_and_default_absence(tmp_path):
    assert TestClient(create_app()).get('/api/schedule/v1/capabilities').status_code == 404
    client = TestClient(create_app(schedule_local=True, schedule_state_root=tmp_path))
    caps = client.get('/api/schedule/v1/capabilities').json()
    assert caps['storage_backend'] == 'LOCAL_SQLITE'
    assert caps['snapshots'] == [{'snapshot_id': 'w08-synthetic-v1'}]
    response = client.post('/api/schedule/v1/replays', json={'snapshot_id': 'w08-synthetic-v1',
                                                               'idempotency_key': 'http', 'speed': 1000})
    assert response.status_code == 202
    job = response.json()
    assert job['counts']['input'] == 53
    assert client.post('/api/schedule/v1/replays', json={'snapshot_id': 'w08-synthetic-v1',
                                'idempotency_key': 'http', 'speed': 1000}).status_code == 200
    url = '/api/schedule/v1/replays/' + job['job_id']
    assert client.post(url + '/actions', json={'action': 'start'}).json()['state'] == 'running'
    stepped = client.post(url + '/actions', json={'action': 'step', 'max_records': 1})
    assert stepped.status_code == 200
    assert stepped.json()['counts']['acked'] == 1
    assert client.get(url).json()['counts']['acked'] == 1
    assert client.post(url + '/actions', json={'action': 'step', 'max_records': 101}).status_code == 422
    assert client.post(url + '/actions', json={'action': 'step', 'client_path': 'x'}).status_code == 422
    assert client.get('/api/schedule/v1/templates?dataset=controls').status_code == 403
    assert client.get('/api/schedule/v1/related').json()['reason'] == 'mapping-unavailable'


def test_bounded_worker_reopens_and_finishes_without_duplicate(tmp_path):
    store = ReplayStore(tmp_path)
    job, _ = store.create(ReplaySpec('w08-synthetic-v1', 'worker', 1000))
    job_id = job['job_id']
    store.action(job_id, 'start')
    first = run_worker(store, job_id, max_steps=2, wall_seconds=2)
    assert first['counts']['acked'] == 2
    reopened = ReplayStore(tmp_path)
    final = run_worker(reopened, job_id, max_steps=53, wall_seconds=10)
    assert final['state'] == 'completed'
    assert final['counts']['quarantined'] == 1
    assert reopened.sink_count(job_id) == 52


def test_state_root_rejects_escape_and_symlink(tmp_path):
    with pytest.raises(ValueError):
        ReplayStore(Path(__file__).resolve().anchor + 'outside-project')
    link = tmp_path / 'linked'
    try:
        link.symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip('symlink privilege unavailable')
    with pytest.raises(ValueError):
        ReplayStore(link)


def test_state_root_rejects_protected_input_and_evidence():
    poc = Path(__file__).resolve().parents[1]
    for forbidden in ('fixtures', 'reports', 'contracts', 'frontend'):
        with pytest.raises(ValueError):
            ReplayStore(poc / forbidden / 'schedule-state')


def test_negative_ack_identity_preserves_offset_and_rows(tmp_path):
    store = ReplayStore(tmp_path)
    job, _ = store.create(ReplaySpec('w08-synthetic-v1', 'badack', 1))
    job_id = job['job_id']
    store.action(job_id, 'start')
    with pytest.raises(RuntimeError, match='acknowledgment identity'):
        store.step(job_id, 2, acknowledge=lambda _: 'wrong-id')
    assert store.get(job_id)['state'] == 'partial_failed'
    assert store.get(job_id)['counts'] == {'input': 53, 'acked': 0, 'quarantined': 0, 'remaining': 53}
    assert store.sink_count(job_id) == 0


def test_value_error_from_sink_is_failure_not_uncommitted_running(tmp_path):
    store = ReplayStore(tmp_path)
    job, _ = store.create(ReplaySpec('w08-synthetic-v1', 'bad-value', 1))
    store.action(job['job_id'], 'start')
    def reject(_):
        raise ValueError('bad sink receipt')
    with pytest.raises(ValueError):
        store.step(job['job_id'], 1, acknowledge=reject)
    assert store.get(job['job_id'])['state'] == 'partial_failed'
    assert store.get(job['job_id'])['counts']['remaining'] == 53


def test_worker_cli_child_reopens_existing_job(tmp_path):
    store = ReplayStore(tmp_path)
    job, _ = store.create(ReplaySpec('w08-synthetic-v1', 'child', 1000))
    store.action(job['job_id'], 'start')
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2]))
    run = subprocess.run([sys.executable, '-B', '-m', 'poc.ingestion.replay', '--state-root', str(tmp_path),
                          '--job-id', job['job_id'], '--max-steps', '2', '--wall-seconds', '2'],
                         capture_output=True, text=True, env=env, timeout=8)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout)['counts']['acked'] == 2
    assert ReplayStore(tmp_path).get(job['job_id'])['counts']['acked'] == 2


def test_api_rejects_invalid_payload_and_missing_job(tmp_path):
    client = TestClient(create_app(schedule_local=True, schedule_state_root=tmp_path))
    base = '/api/schedule/v1/replays'
    for bad in ({'snapshot_id': 'http://external', 'idempotency_key': 'k', 'speed': 1.0},
                {'snapshot_id': 'w08-synthetic-v1', 'idempotency_key': 'k', 'speed': 0.0},
                {'snapshot_id': 'w08-synthetic-v1', 'idempotency_key': 'k', 'speed': 1.0, 'path': '/x'}):
        assert client.post(base, json=bad).status_code == 422
    assert client.get(base + '/missing').status_code == 404
    assert client.post(base + '/missing/actions', json={'action': 'start'}).status_code == 404
    assert client.get('/api/schedule/v1/groups').status_code == 503
    assert client.get('/api/schedule/v1/related?dataset=controls').status_code == 403


def test_api_missing_registered_source_is_dependency_failure(tmp_path, monkeypatch):
    from poc.backend import schedule
    client = TestClient(create_app(schedule_local=True, schedule_state_root=tmp_path))
    def unavailable():
        raise OSError('private path never returned')
    monkeypatch.setattr(schedule, 'load_fixture', unavailable)
    result = client.post('/api/schedule/v1/replays', json={'snapshot_id': 'w08-synthetic-v1',
                       'idempotency_key': 'missing-source', 'speed': 1.0})
    assert result.status_code == 503
    assert 'private path' not in result.text


def test_actual_loader_value_error_is_dependency_not_invalid_snapshot(tmp_path, monkeypatch):
    from poc.ingestion import w08_fixture
    client = TestClient(create_app(schedule_local=True, schedule_state_root=tmp_path / 'state'))
    monkeypatch.setattr(w08_fixture, 'ROOT', tmp_path / 'absent')
    base = '/api/schedule/v1/replays'
    valid = {'snapshot_id': 'w08-synthetic-v1', 'idempotency_key': 'missing', 'speed': 1.0}
    unavailable = client.post(base, json=valid)
    assert unavailable.status_code == 503
    assert str(tmp_path) not in unavailable.text
    invalid = client.post(base, json={**valid, 'snapshot_id': 'not-registered'})
    assert invalid.status_code == 422


def test_callback_key_error_rolls_back_and_missing_job_stays_404(tmp_path):
    store = ReplayStore(tmp_path)
    job, _ = store.create(ReplaySpec('w08-synthetic-v1', 'key-error', 1))
    job_id = job['job_id']
    store.action(job_id, 'start')
    receipts = []
    def acknowledge(payload):
        receipts.append(payload['record_id'])
        if len(receipts) == 2:
            raise KeyError('unavailable receipt')
        return payload['record_id']
    with pytest.raises(KeyError):
        store.step(job_id, 3, acknowledge=acknowledge)
    assert store.get(job_id)['state'] == 'partial_failed'
    assert store.get(job_id)['counts']['remaining'] == 53
    assert store.sink_count(job_id) == 0
    client = TestClient(create_app(schedule_local=True, schedule_state_root=tmp_path))
    assert client.post('/api/schedule/v1/replays/missing/actions', json={'action': 'step'}).status_code == 404
    store.action(job_id, 'resume')
    assert store.step(job_id, 3)['counts']['acked'] == 3
    assert store.sink_count(job_id) == 3


def test_protected_repositories_reject_before_mkdir_and_operator_state_allowed(tmp_path, monkeypatch):
    project = Path(__file__).resolve().parents[1]
    main = Path('C:/Users/thnh2k5/project-n3-10/poc')
    targets = [main, project, main.parent,
               main / 'reports' / 'no-write', main / '.git' / 'no-write',
               project / 'reports' / 'no-write', project / 'fixtures' / 'no-write',
               project / '.git' / 'no-write']
    original_mkdir = Path.mkdir
    calls = []
    def guarded_mkdir(path, *args, **kwargs):
        if any(path == target for target in targets):
            calls.append(path)
            raise AssertionError('protected mkdir attempted')
        return original_mkdir(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'mkdir', guarded_mkdir)
    for target in targets:
        with pytest.raises(ValueError):
            state_root(target)
    assert calls == []
    assert state_root(tmp_path / 'operator') == tmp_path / 'operator'


def test_related_echoes_selected_dataset_and_controls_gate(tmp_path):
    base = '/api/schedule/v1/related'
    disabled = TestClient(create_app(schedule_local=True, schedule_state_root=tmp_path))
    assert disabled.get(base + '?dataset=controls').status_code == 403
    enabled = TestClient(create_app(schedule_local=True, schedule_state_root=tmp_path,
                                    point_rule_controls=True))
    for dataset in ('registered', 'controls'):
        response = enabled.get(base + '?dataset=' + dataset)
        assert response.status_code == 200
        assert response.json()['dataset'] == dataset
        assert response.json()['related'] == []
        assert response.json()['reason'] == 'mapping-unavailable'
    assert enabled.get(base + '?dataset=foreign').status_code == 422
    assert enabled.get('/api/schedule/v1/templates').status_code == 503
    assert enabled.get('/api/schedule/v1/groups').status_code == 503