"""Scoped filter choices, including timezone and incomplete-source boundaries."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from fastapi.testclient import TestClient

from poc.backend.app import create_app
from poc.backend.filter_options import build_options
from poc.storage.custom_intake import SqliteCustomStore
from poc.storage.opensearch import StorageError

BASE = '/api/custom-intake/v1'


def test_public_metadata_counts_and_time_bounds_never_infer_timezone():
    rows = [dict(severity='ERROR', source_id='a', event_time='2026-12-30T08:00:00+07:00', message_redacted='DO_NOT_INCLUDE'),
            dict(severity='INFO', source_id='a', event_time=None, source_time='2026-12-29T22:00:00'),
            dict(severity='ERROR', source_id='a', event_time='2026-12-30T02:00:00Z')]
    data = build_options(rows, stream='log', source_id='a')
    assert data['values']['severity'] == [{'value': 'ERROR', 'count': 2}, {'value': 'INFO', 'count': 1}]
    assert data['time'] == dict(min='2026-12-30T01:00:00+00:00', max='2026-12-30T02:00:00+00:00', known=2, unknown=1)
    assert 'DO_NOT_INCLUDE' not in json.dumps(data)
    assert build_options([{'event_time': None}])['time'] == dict(min=None, max=None, known=0, unknown=1)


def test_actual_custom_choices_are_scoped_to_complete_source_and_stream():
    root = Path(__file__).resolve().parents[2]
    with TemporaryDirectory(prefix='filter-test-', dir=root) as folder:
        with TestClient(create_app(custom_intake=True, custom_store=SqliteCustomStore(Path(folder)))) as client:
            for source, severity in [('chosen', 'INFO'), ('chosen', 'ERROR'), ('other', 'FATAL')]:
                data = dict(filename='test.jsonl', format='jsonl', stream='log', source_id=source, source_kind='SYNTHETIC',
                    content=json.dumps(dict(timestamp='2026-12-30T08:00:00+07:00', severity=severity, message='Synthetic message')))
                assert client.post(BASE + '/uploads', json=data).status_code == 200
            response = client.get(BASE + '/filter-options?stream=log&source_id=chosen')
            assert response.status_code == 200
            body = response.json()
            assert body['total'] == 2
            assert {v['value'] for v in body['values']['severity']} == {'INFO', 'ERROR'}
            assert body['source_id'] == 'chosen' and body['stream'] == 'log'
            assert client.get(BASE + '/filter-options?stream=metric&source_id=chosen').json()['total'] == 0
            assert client.get(BASE + '/filter-options?source_id=../other').status_code == 422
            assert client.get('/static/filter-controls.js').status_code == 200


@pytest.mark.parametrize('total,items', [(5001, []), (2, []), (1, [{'source_id': 'foreign', 'stream': 'log'}])])
def test_partial_or_foreign_metadata_is_rejected(total, items):
    class Store:
        def query(self, *args, **kwargs):
            return {'total': total, 'items': items}
    with TestClient(create_app(custom_intake=True, custom_store=Store())) as client:
        assert client.get(BASE + '/filter-options?source_id=chosen').status_code in (422, 503)


def test_options_keep_dependency_error_and_opt_in_boundary():
    class Store:
        def query(self, *args, **kwargs):
            raise StorageError('DO_NOT_ECHO')
    with TestClient(create_app(custom_intake=True, custom_store=Store())) as client:
        res = client.get(BASE + '/filter-options?source_id=chosen')
        assert res.status_code == 503 and 'DO_NOT_ECHO' not in res.text
    with TestClient(create_app()) as client:
        assert client.get(BASE + '/filter-options?source_id=chosen').status_code == 404
        assert client.get('/api/w08/point-rule-v1/filter-options?dataset=controls').status_code == 403


@pytest.mark.parametrize('stream', ['log', 'metric'])
def test_w08_and_controls_choices_follow_dataset(stream):
    with TestClient(create_app(point_rule_controls=True)) as client:
        original = client.get('/api/w08/filter-options', params={'stream': stream}).json()
        assert original['stream'] == stream and original['total'] > 0
        for dataset, prefix in [('registered', 'w08-'), ('controls', 'w08-control-')]:
            res = client.get('/api/w08/point-rule-v1/filter-options', params=dict(stream=stream, dataset=dataset))
            assert res.status_code == 200
            data = res.json()
            assert data['dataset'] == dataset and data['stream'] == stream
            assert [v['value'] for v in data['values']['source_id']] == [prefix + stream]
